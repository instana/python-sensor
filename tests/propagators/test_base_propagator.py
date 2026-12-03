# (c) Copyright IBM Corp. 2024

import logging
from collections.abc import Generator
from typing import Optional
from unittest.mock import Mock, patch

import pytest

from instana.propagators.base_propagator import BasePropagator
from instana.propagators.http_propagator import HTTPPropagator
from instana.span.span import get_current_span
from instana.span_context import SpanContext


class TestBasePropagator:
    @pytest.fixture(autouse=True)
    def _resource(self) -> Generator[None, None, None]:
        self.propagator = BasePropagator()
        yield
        self.propagator = None

    def test_extract_headers_dict(self) -> None:
        carrier_as_a_dict = {"key": "value"}
        assert carrier_as_a_dict == self.propagator.extract_headers_dict(
            carrier_as_a_dict
        )
        mocked_carrier = Mock()
        mocked_carrier.__dict__ = carrier_as_a_dict
        assert carrier_as_a_dict == self.propagator.extract_headers_dict(mocked_carrier)
        wrong_carrier = "value"
        assert self.propagator.extract_headers_dict(wrong_carrier) is None

    def test_get_ctx_level(self) -> None:
        assert self.propagator._get_ctx_level("3,4") == 3
        assert self.propagator._get_ctx_level("wrong_data") == 1

    def test_get_correlation_properties(self) -> None:
        a, b = self.propagator._get_correlation_properties(
            ",correlationType=3;correlationId=5;"
        )
        assert a == "3"
        assert b == "5"
        assert "3", (
            self.propagator._get_correlation_properties(  # noqa: E711
                ",correlationType=3;"
            )
            is None
        )

    def test_get_participating_trace_context(self, span_context) -> None:
        traceparent, tracestate = self.propagator._get_participating_trace_context(
            span_context
        )
        assert traceparent == "00-00000000000000001926b88ec9ee75ab-5fb1cff576b7e2f5-01"
        assert tracestate == "in=1926b88ec9ee75ab;5fb1cff576b7e2f5"

    def test_extract_instana_headers(self) -> None:
        dc = {
            "x-instana-t": "123456789",
            "x-instana-s": "12345",
            "x-instana-l": str.encode(",correlationType=3;correlationId=5;"),
            "x-instana-synthetic": "1",
        }
        trace_id, span_id, level, synthetic = self.propagator.extract_instana_headers(
            dc=dc
        )
        assert trace_id == "123456789"
        assert span_id == "12345"
        assert level == ",correlationType=3;correlationId=5;"
        assert synthetic

    def test_extract(self) -> None:
        carrier = {
            "x-instana-t": "123456789",
            "x-instana-s": "12345",
            "x-instana-l": str.encode("3,correlationId=5;"),
            "x-instana-synthetic": "1",
            "traceparent": "00-1812338823475918251-6895521157646639861-01",
            "tracestate": "in=1812338823475918251;6895521157646639861",
        }
        span_context = self.propagator.extract(
            carrier=carrier, disable_w3c_trace_context=True
        )
        assert span_context
        span_context = self.propagator.extract(carrier=carrier)
        span_context = self.propagator.extract(
            carrier=None, disable_w3c_trace_context=True
        )
        assert not span_context
        carrier.pop("x-instana-t", None)
        carrier.pop("x-instana-s", None)
        span_context = self.propagator.extract(carrier=carrier)
        assert span_context
        carrier = {
            "x-instana-t": "123456789",
            "x-instana-s": "12345",
            "x-instana-l": "2,correlationType=3;correlationId=5;",
            "x-instana-synthetic": "1",
            "traceparent": "00-4bf92f3577b34da61234567899999999-1234567890888888-01",
            "tracestate": "in=1812338823475918251;6895521157646639861",
        }
        span_context = self.propagator.extract(carrier=carrier)
        assert span_context


class TestIsServerTimingDisabled:
    @pytest.mark.parametrize("value", [True, False])
    def test_reads_agent_option(self, value: bool) -> None:
        agent = Mock()
        agent.options.disable_server_timing = value
        with patch("instana.singletons.get_agent", return_value=agent):
            assert BasePropagator.is_server_timing_disabled() is value

    def test_agent_without_options_defaults_to_enabled(self) -> None:
        agent = Mock(spec=[])
        with patch("instana.singletons.get_agent", return_value=agent):
            assert BasePropagator.is_server_timing_disabled() is False

    def test_no_agent_defaults_to_enabled(self) -> None:
        with patch("instana.singletons.get_agent", return_value=None):
            assert BasePropagator.is_server_timing_disabled() is False

    def test_exception_defaults_to_enabled(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level(logging.DEBUG, logger="instana")
        with patch("instana.singletons.get_agent", side_effect=RuntimeError("boom")):
            assert BasePropagator.is_server_timing_disabled() is False
        assert "is_server_timing_disabled error:" in caplog.messages


class TestIsW3cSampledFlagInheritanceDisabled:
    @pytest.mark.parametrize("value", [True, False])
    def test_reads_agent_option(self, value: bool) -> None:
        agent = Mock()
        agent.options.disable_w3c_sampled_flag_inheritance = value
        with patch("instana.singletons.get_agent", return_value=agent):
            assert BasePropagator.is_w3c_sampled_flag_inheritance_disabled() is value

    def test_agent_without_options_defaults_to_inheriting(self) -> None:
        agent = Mock(spec=[])
        with patch("instana.singletons.get_agent", return_value=agent):
            assert BasePropagator.is_w3c_sampled_flag_inheritance_disabled() is False

    def test_no_agent_defaults_to_inheriting(self) -> None:
        with patch("instana.singletons.get_agent", return_value=None):
            assert BasePropagator.is_w3c_sampled_flag_inheritance_disabled() is False

    def test_exception_defaults_to_inheriting(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level(logging.DEBUG, logger="instana")
        with patch("instana.singletons.get_agent", side_effect=RuntimeError("boom")):
            assert BasePropagator.is_w3c_sampled_flag_inheritance_disabled() is False
        assert "is_w3c_sampled_flag_inheritance_disabled error:" in caplog.messages


class TestW3cSampledFlag:
    TRACE_ID = "0af7651916cd43dd8448eb211c80319c"
    PARENT_ID = "b9c7c989f97918e1"
    INSTANA_T = "1234567890abcdef"
    INSTANA_S = "fedcba0987654321"

    @pytest.fixture(autouse=True)
    def _resource(self) -> Generator[None, None, None]:
        self.propagator = HTTPPropagator()
        yield
        self.propagator = None

    def _extract(self, headers: dict[str, str], disabled: bool = False) -> SpanContext:
        with patch.object(
            BasePropagator,
            "is_w3c_sampled_flag_inheritance_disabled",
            return_value=disabled,
        ):
            ctx = self.propagator.extract(headers)
        return get_current_span(ctx).get_span_context()

    def _traceparent(self, flags: str) -> str:
        return f"00-{self.TRACE_ID}-{self.PARENT_ID}-{flags}"

    @pytest.mark.parametrize(
        "flags, instana_l, with_ts, disabled, expected_level",
        [
            # no X-INSTANA-L: the sampled flag decides
            ("00", None, False, False, 0),
            ("01", None, False, False, 1),
            ("03", None, False, False, 1),
            ("02", None, False, False, 0),
            # X-INSTANA-T/S do not influence the level
            ("00", None, True, False, 0),
            ("01", None, True, False, 1),
            # X-INSTANA-L takes precedence
            ("00", "1", False, False, 1),
            ("01", "0", False, False, 0),
            ("00", "1", True, False, 1),
            # option enabled: the sampled flag is ignored
            ("00", None, False, True, 1),
            ("00", None, True, True, 1),
            ("00", "0", False, True, 0),
        ],
    )
    def test_level(
        self,
        flags: str,
        instana_l: Optional[str],
        with_ts: bool,
        disabled: bool,
        expected_level: int,
    ) -> None:
        headers = {"traceparent": self._traceparent(flags)}
        if instana_l is not None:
            headers["X-INSTANA-L"] = instana_l
        if with_ts:
            headers["X-INSTANA-T"] = self.INSTANA_T
            headers["X-INSTANA-S"] = self.INSTANA_S

        span_context = self._extract(headers, disabled)

        assert span_context.level == expected_level
        assert span_context.suppression is (expected_level == 0)

    def test_no_traceparent_is_not_suppressed(self) -> None:
        assert self._extract({}).level == 1

    def test_invalid_traceparent_is_not_suppressed(self) -> None:
        span_context = self._extract(
            {"traceparent": f"00-{'0' * 32}-{self.PARENT_ID}-00"}
        )
        assert span_context.level == 1

    def test_other_protocols_do_not_read_the_traceparent(self) -> None:
        with patch.object(
            BasePropagator,
            "is_w3c_sampled_flag_inheritance_disabled",
            return_value=False,
        ):
            ctx = self.propagator.extract(
                {"traceparent": self._traceparent("00")},
                disable_w3c_trace_context=True,
            )
        assert get_current_span(ctx).get_span_context().level == 1

    def test_suppressed_by_flag_with_instana_ids_keeps_the_incoming_parent_id(
        self,
    ) -> None:
        span_context = self._extract(
            {
                "traceparent": self._traceparent("00"),
                "X-INSTANA-T": self.INSTANA_T,
                "X-INSTANA-S": self.INSTANA_S,
            }
        )
        carrier = {}
        self.propagator.inject(span_context, carrier)

        assert carrier == {
            "X-INSTANA-L": "0",
            "traceparent": self._traceparent("00"),
        }

    def test_suppressed_by_flag_does_not_touch_the_tracestate(self) -> None:
        tracestate = "congo=ucfJifl5GOE,ot=th:8;rv:abcd"
        span_context = self._extract(
            {"traceparent": self._traceparent("00"), "tracestate": tracestate}
        )
        carrier = {}
        self.propagator.inject(span_context, carrier)

        assert carrier == {
            "X-INSTANA-L": "0",
            "traceparent": self._traceparent("00"),
            "tracestate": tracestate,
        }

    def test_option_enabled_forwards_sampled_and_removes_th(self) -> None:
        span_context = self._extract(
            {
                "traceparent": self._traceparent("00"),
                "tracestate": "congo=ucfJifl5GOE,ot=th:8;rv:abcd",
            },
            disabled=True,
        )
        carrier = {}
        with patch.object(
            BasePropagator,
            "is_w3c_sampled_flag_inheritance_disabled",
            return_value=True,
        ):
            self.propagator.inject(span_context, carrier)

        assert carrier["X-INSTANA-L"] == "1"
        assert carrier["traceparent"].endswith("-01")
        assert carrier["tracestate"].startswith("in=")
        assert carrier["tracestate"].split(",")[1:] == [
            "ot=rv:abcd",
            "congo=ucfJifl5GOE",
        ]

    def test_option_disabled_keeps_th_in_the_tracestate(self) -> None:
        span_context = self._extract(
            {
                "traceparent": self._traceparent("01"),
                "tracestate": "ot=th:8;rv:abcd",
            }
        )
        carrier = {}
        with patch.object(
            BasePropagator,
            "is_w3c_sampled_flag_inheritance_disabled",
            return_value=False,
        ):
            self.propagator.inject(span_context, carrier)

        assert carrier["tracestate"].split(",")[1:] == ["ot=th:8;rv:abcd"]

    @pytest.mark.parametrize(
        "flags, expected_parent_id",
        [
            # incoming sampled=0 is propagated with its own parent-id
            ("00", "b9c7c989f97918e1"),
            # X-INSTANA-L: 0 with incoming sampled=1: a new parent-id is used
            ("01", "00f067aa0ba902b7"),
        ],
    )
    def test_inject_suppressed_exit_context_parent_id(
        self, flags: str, expected_parent_id: str
    ) -> None:
        exit_span_context = SpanContext(
            trace_id=int(self.INSTANA_T, 16),
            span_id=int("00f067aa0ba902b7", 16),
            is_remote=False,
            level=0,
            traceparent=f"00-{self.TRACE_ID}-{self.PARENT_ID}-{flags}",
        )
        carrier = {}
        self.propagator.inject(exit_span_context, carrier)

        assert (
            carrier["traceparent"]
            == f"00-{self.TRACE_ID}-{expected_parent_id}-00"
        )
