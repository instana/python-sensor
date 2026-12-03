# (c) Copyright IBM Corp. 2021
# (c) Copyright Instana Inc. 2021

from typing import Optional, Union

from ..log import logger


class InstanaAncestor:
    def __init__(self, trace_id, parent_id):
        self.t = trace_id
        self.p = parent_id


class Tracestate:
    MAX_NUMBER_OF_LIST_MEMBERS = 32
    REMOVE_ENTRIES_LARGER_THAN = 128

    @staticmethod
    def get_instana_ancestor(tracestate):
        """
        Constructs the instana ancestor object and returns it
        :param tracestate: the original tracestate value
        :return: instana ancestor instance
        """
        try:
            in_list_member = tracestate.strip().split("in=")[1].split(",")[0]

            ia = InstanaAncestor(
                trace_id=in_list_member.split(";")[0],
                parent_id=in_list_member.split(";")[1],
            )
            return ia

        except Exception:
            logger.debug("extract instana ancestor error:", exc_info=True)
        return None

    def update_tracestate(
        self,
        tracestate: Optional[str],
        in_trace_id: Union[str, int],
        in_span_id: Union[str, int],
    ) -> Optional[str]:
        """
        Method to update the tracestate property with the instana trace_id and span_id

        :param tracestate: original tracestate header
        :param in_trace_id: instana trace_id
        :param in_span_id: instana parent_id
        :return: tracestate updated
        """
        try:
            span_id = (
                in_span_id.zfill(16) if not isinstance(in_span_id, int) else in_span_id
            )
            instana_tracestate = f"in={in_trace_id};{span_id}"
            if tracestate is None or tracestate == "":
                tracestate = instana_tracestate
            else:
                # remove the existing in= entry
                if "in=" in tracestate:
                    splitted = tracestate.split("in=")
                    before_in = splitted[0]
                    after_in = splitted[1].split(",")[1:]
                    tracestate = "{}{}".format(before_in, ",".join(after_in))
                # tracestate can contain a max of 32 list members, if it contains up to 31
                # we can safely add the instana one without the need to truncate anything
                if len(tracestate.split(",")) <= self.MAX_NUMBER_OF_LIST_MEMBERS - 1:
                    tracestate = f"{instana_tracestate},{tracestate}"
                else:
                    list_members = tracestate.split(",")
                    list_members_to_remove = (
                        len(list_members) - self.MAX_NUMBER_OF_LIST_MEMBERS + 1
                    )
                    # Number 1 priority members to be removed are the ones larger than 128 characters
                    for i, m in reversed(list(enumerate(list_members))):
                        if len(m) > self.REMOVE_ENTRIES_LARGER_THAN:
                            list_members.pop(i)
                            list_members_to_remove -= 1
                        if list_members_to_remove == 0:
                            break
                    # if there are still more than 31 list members remaining, we remove as many members
                    # from the end as necessary to remain just 31 list members
                    while list_members_to_remove > 0:
                        list_members.pop()
                        list_members_to_remove -= 1
                    # update the tracestate containing just 31 list members
                    tracestate = ",".join(list_members)
                    # adding instana as first list member, total of 32 list members
                    tracestate = f"{instana_tracestate},{tracestate}"
        except Exception:
            logger.debug(
                f"Something went wrong while updating tracestate: {tracestate}:",
                exc_info=True,
            )

        return tracestate

    @staticmethod
    def remove_ot_threshold(tracestate: str) -> str:
        """
        Remove the OpenTelemetry sampling threshold (th) from the ot list member.

        Other sub-keys (e.g. rv) and all other list members are left untouched.
        Per W3C Trace Context §3.5, the modified ot entry is moved right after in=.
        The ot list member is dropped if it has no sub-keys left.

        :param tracestate: tracestate header
        :return: tracestate without the th sub-key of the ot list member
        """
        if not tracestate or "ot=" not in tracestate:
            return tracestate

        try:
            members = [m.strip() for m in tracestate.split(",") if m.strip()]
            in_member = None
            ot_member = None
            th_found = False
            other_members = []

            for member in members:
                if member.startswith("in="):
                    in_member = member
                elif member.startswith("ot="):
                    raw_subkeys = [sk for sk in member[len("ot=") :].split(";") if sk]
                    sub_keys = [sk for sk in raw_subkeys if not sk.startswith("th:")]
                    if len(sub_keys) != len(raw_subkeys):
                        th_found = True
                    if sub_keys:
                        ot_member = f"ot={';'.join(sub_keys)}"
                else:
                    other_members.append(member)

            if not th_found:
                return tracestate

            result = []
            if in_member:
                result.append(in_member)
            if ot_member:
                result.append(ot_member)
            result.extend(other_members)
            return ",".join(result)
        except Exception:
            logger.debug(
                f"tracestate remove_ot_threshold error: {tracestate}:",
                exc_info=True,
            )
            return tracestate
