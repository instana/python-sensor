# (c) Copyright IBM Corp. 2021, 2025
# (c) Copyright Instana Inc. 2016

"""
Option classes for the in-process Instana agent

The description and hierarchy of the classes in this file are as follows:

BaseOptions - base class for all environments.  Holds settings common to all.
  - StandardOptions - The options class used when running directly on a host/node with an Instana agent
  - ServerlessOptions - Base class for serverless environments.  Holds settings common to all serverless environments.
    - AWSLambdaOptions - Options class for AWS Lambda.  Holds settings specific to AWS Lambda.
    - AWSFargateOptions - Options class for AWS Fargate.  Holds settings specific to AWS Fargate.
    - GCROptions - Options class for Google cloud Run.  Holds settings specific to GCR.
"""

import logging
import os
from typing import Any, Sequence, Union

from instana.configurator import config
from instana.log import logger
from instana.util.config import (
    SPAN_TYPE_TO_CATEGORY,
    get_disable_server_timing_from_yaml,
    get_disable_trace_configurations_from_env,
    get_disable_trace_configurations_from_local,
    get_disable_trace_configurations_from_yaml,
    get_disable_w3c_sampled_flag_inheritance_from_yaml,
    get_http_exit_classification_from_yaml,
    get_stack_trace_config_from_yaml,
    is_truthy,
    parse_filter_rules,
    parse_filter_rules_env_vars,
    parse_filter_rules_yaml,
    parse_span_disabling,
    parse_technology_stack_trace_config,
    validate_stack_trace_length,
    validate_stack_trace_level,
)
from instana.util.runtime import determine_service_name


class BaseOptions(object):
    """Base class for all option classes.  Holds items common to all"""

    def __init__(self, **kwds: dict[str, Any]) -> None:
        self.debug = False
        self.log_level = logging.WARN
        self.service_name = determine_service_name()
        self.extra_http_headers = None
        self.allow_exit_as_root = False
        self.span_filters = {}
        self.kafka_trace_correlation = True

        # disabled_spans lists all categories and types that should be disabled
        self.disabled_spans = []
        # enabled_spans lists all categories and types that should be enabled, preceding disabled_spans
        self.enabled_spans = []

        # HTTP exit span 4xx error classification (opt-in)
        self.http_exit_classify_all_4xx_as_errors = False
        self.http_exit_classify_as_errors = []

        # Stack trace configuration - global defaults
        self.stack_trace_level = "all"  # Options: "all", "error", "none"
        self.stack_trace_length = 30  # Default: 30, recommended range: 10-40

        # Disable injection of the Server-Timing response header (tracing.global.disable-server-timing)
        self.disable_server_timing = False

        # Ignore the sampled flag of the incoming W3C traceparent header
        # (tracing.global.disable-w3c-sampled-flag-inheritance)
        self.disable_w3c_sampled_flag_inheritance = False

        # Technology-specific stack trace overrides
        # Format: {"kafka": {"level": "all", "length": 25}, "redis": {"level": "error", "length": 20}}
        self.stack_trace_technology_config = {}

        self.set_trace_configurations()

        # Defaults
        self.secrets_matcher = "contains-ignore-case"
        self.secrets_list = ["key", "pass", "secret"]

        # Env var format: <matcher>:<secret>[,<secret>]
        self.secrets = os.environ.get("INSTANA_SECRETS", None)

        if self.secrets is not None:
            parts = self.secrets.split(":")
            if len(parts) == 2:
                self.secrets_matcher = parts[0]
                self.secrets_list = parts[1].split(",")
            else:
                logger.warning(
                    f"Couldn't parse INSTANA_SECRETS env var: {self.secrets}"
                )

        self.__dict__.update(kwds)

    def set_trace_configurations(self) -> None:
        """
        Set tracing configurations from the environment variables and config file.
        @return: None
        """
        # Use self.configurations to not read local configuration file
        # in set_tracing method
        if "INSTANA_DEBUG" in os.environ:
            self.log_level = logging.DEBUG
            self.debug = True

        if "INSTANA_EXTRA_HTTP_HEADERS" in os.environ:
            self.extra_http_headers = (
                str(os.environ["INSTANA_EXTRA_HTTP_HEADERS"]).lower().split(";")
            )

        # Check if either of the environment variables is truthy
        if is_truthy(os.environ.get("INSTANA_ALLOW_EXIT_AS_ROOT", None)) or is_truthy(
            os.environ.get("INSTANA_ALLOW_ROOT_EXIT_SPAN", None)
        ):
            self.allow_exit_as_root = True

        if "INSTANA_KAFKA_TRACE_CORRELATION" in os.environ:
            self.kafka_trace_correlation = is_truthy(
                os.environ["INSTANA_KAFKA_TRACE_CORRELATION"]
            )
        elif isinstance(config.get("tracing"), dict) and "kafka" in config["tracing"]:
            self.kafka_trace_correlation = config["tracing"]["kafka"].get(
                "trace_correlation", True
            )

        if "INSTANA_ASYNCIO_TASK_CONTEXT_PROPAGATION" in os.environ:
            config["asyncio_task_context_propagation"]["enabled"] = is_truthy(
                os.environ["INSTANA_ASYNCIO_TASK_CONTEXT_PROPAGATION"]
            )

        self.set_http_exit_classification_configurations()
        self.set_disable_trace_configurations()
        self.set_stack_trace_configurations()
        self.set_disable_server_timing_configuration()
        self.set_disable_w3c_sampled_flag_inheritance_configuration()
        self.set_span_filter_configurations()

    def set_http_exit_classification_configurations(self) -> None:
        """Set HTTP exit span 4xx classification from environment variables or config file."""
        env_classify_as_errors = os.environ.get(
            "INSTANA_TRACING_HTTP_EXIT_CLASSIFY_AS_ERRORS", None
        )
        if env_classify_as_errors is not None:
            codes = []
            for part in env_classify_as_errors.split(","):
                part = part.strip()
                if part.isdigit():
                    code = int(part)
                    if 400 <= code <= 499:
                        codes.append(code)
                    else:
                        logger.warning(
                            "Ignoring out-of-range value in"
                            " INSTANA_TRACING_HTTP_EXIT_CLASSIFY_AS_ERRORS:"
                            f" {code}, must be 400-499"
                        )
                elif part:
                    logger.warning(
                        "Ignoring non-integer value in"
                        f" INSTANA_TRACING_HTTP_EXIT_CLASSIFY_AS_ERRORS: {part}"
                    )
            if codes:
                self.http_exit_classify_as_errors = codes
        elif "INSTANA_TRACING_HTTP_EXIT_CLASSIFY_ALL_4XX_AS_ERRORS" in os.environ:
            self.http_exit_classify_all_4xx_as_errors = is_truthy(
                os.environ["INSTANA_TRACING_HTTP_EXIT_CLASSIFY_ALL_4XX_AS_ERRORS"]
            )
            logger.debug(
                "INSTANA_TRACING_HTTP_EXIT_CLASSIFY_ALL_4XX_AS_ERRORS = True"
            )
        elif "INSTANA_CONFIG_PATH" in os.environ:
            self.http_exit_classify_all_4xx_as_errors, self.http_exit_classify_as_errors = get_http_exit_classification_from_yaml()

    def _add_instana_agent_span_filter(self) -> None:
        """Add Instana agent span filter to exclude internal spans."""
        if "exclude" not in self.span_filters:
            self.span_filters["exclude"] = []
        self.span_filters["exclude"].extend([
            {
                "name": "filter-internal-spans-by-url",
                "attributes": [
                    {
                        "key": "http.url",
                        "values": ["com.instana"],
                        "match_type": "contains",
                    }
                ],
            },
            {
                "name": "filter-internal-spans-by-host",
                "attributes": [
                    {
                        "key": "http.host",
                        "values": ["com.instana"],
                        "match_type": "contains",
                    }
                ],
            },
            {
                "name": "filter-internal-sdk-spans-by-url",
                "attributes": [
                    {
                        "key": "sdk.custom.tags.http.url",
                        "values": ["com.instana"],
                        "match_type": "contains",
                    }
                ],
            },
        ])

    def _apply_env_stack_trace_config(self) -> None:
        """Apply stack trace configuration from environment variables."""
        if "INSTANA_STACK_TRACE" in os.environ and (
            validated_level := validate_stack_trace_level(
                os.environ["INSTANA_STACK_TRACE"], "from INSTANA_STACK_TRACE"
            )
        ):
            self.stack_trace_level = validated_level

        if "INSTANA_STACK_TRACE_LENGTH" in os.environ and (
            validated_length := validate_stack_trace_length(
                os.environ["INSTANA_STACK_TRACE_LENGTH"],
                "from INSTANA_STACK_TRACE_LENGTH",
            )
        ):
            self.stack_trace_length = validated_length

    def _apply_yaml_stack_trace_config(self) -> None:
        """Apply stack trace configuration from YAML file."""
        yaml_level, yaml_length, yaml_tech_config = get_stack_trace_config_from_yaml()
        if "INSTANA_STACK_TRACE" not in os.environ:
            self.stack_trace_level = yaml_level
        if "INSTANA_STACK_TRACE_LENGTH" not in os.environ:
            self.stack_trace_length = yaml_length
        self.stack_trace_technology_config.update(yaml_tech_config)

    def _apply_in_code_stack_trace_config(self) -> None:
        """Apply stack trace configuration from in-code config."""
        if (
            not isinstance(config.get("tracing"), dict)
            or "global" not in config["tracing"]
        ):
            return

        global_config = config["tracing"]["global"]

        if (
            "INSTANA_STACK_TRACE" not in os.environ
            and "stack_trace" in global_config
            and (
                validated_level := validate_stack_trace_level(
                    global_config["stack_trace"], "from in-code config"
                )
            )
        ):
            self.stack_trace_level = validated_level

        if (
            "INSTANA_STACK_TRACE_LENGTH" not in os.environ
            and "stack_trace_length" in global_config
        ) and (
            validated_length := validate_stack_trace_length(
                global_config["stack_trace_length"], "from in-code config"
            )
        ):
            self.stack_trace_length = validated_length

        # Technology-specific overrides from in-code config
        for tech_name, tech_data in config["tracing"].items():
            if tech_name == "global" or not isinstance(tech_data, dict):
                continue

            tech_stack_config = parse_technology_stack_trace_config(
                tech_data,
                level_key="stack_trace",
                length_key="stack_trace_length",
                tech_name=tech_name,
            )

            if tech_stack_config:
                self.stack_trace_technology_config[tech_name] = tech_stack_config

    def set_stack_trace_configurations(self) -> None:
        """
        Set stack trace configurations following precedence:
        environment variables > INSTANA_CONFIG_PATH > in-code config > agent config > defaults
        """
        # 1. Environment variables (highest priority)
        self._apply_env_stack_trace_config()

        # 2. INSTANA_CONFIG_PATH (YAML file) - includes tech-specific overrides
        if "INSTANA_CONFIG_PATH" in os.environ:
            self._apply_yaml_stack_trace_config()
        # 3. In-code (local) configuration - includes tech-specific overrides
        elif isinstance(config.get("tracing"), dict):
            self._apply_in_code_stack_trace_config()

    @staticmethod
    def _has_env_disable_server_timing() -> bool:
        """
        Return True if INSTANA_TRACING_DISABLE_SERVER_TIMING is set to a non-empty value.

        An empty string is treated as unset, so it does not take precedence over
        the YAML file or agent config. Any non-empty value (even a non-truthy one
        such as "false" or "0") is an explicit setting and takes precedence.
        """
        return bool(os.environ.get("INSTANA_TRACING_DISABLE_SERVER_TIMING"))

    def set_disable_server_timing_configuration(self) -> None:
        """
        Set disable-server-timing following precedence:
        INSTANA_TRACING_DISABLE_SERVER_TIMING > INSTANA_CONFIG_PATH > agent config > default (False)
        The agent config is handled in StandardOptions.set_tracing().
        """
        if self._has_env_disable_server_timing():
            self.disable_server_timing = is_truthy(
                os.environ["INSTANA_TRACING_DISABLE_SERVER_TIMING"]
            )
        elif "INSTANA_CONFIG_PATH" in os.environ:
            self.disable_server_timing = get_disable_server_timing_from_yaml()

    @staticmethod
    def _has_env_disable_w3c_sampled_flag_inheritance() -> bool:
        """
        Check whether the sampled flag inheritance env var is set.

        An empty INSTANA_TRACING_DISABLE_W3C_SAMPLED_FLAG_INHERITANCE is treated as
        unset, so it does not take precedence over the YAML file or agent config.

        :return: True if the env var is set to a non-empty value.
        """
        return bool(
            os.environ.get("INSTANA_TRACING_DISABLE_W3C_SAMPLED_FLAG_INHERITANCE")
        )

    def set_disable_w3c_sampled_flag_inheritance_configuration(self) -> None:
        """
        Set disable-w3c-sampled-flag-inheritance from the environment or YAML.

        Precedence: INSTANA_TRACING_DISABLE_W3C_SAMPLED_FLAG_INHERITANCE >
        INSTANA_CONFIG_PATH > agent config > default (False).
        The agent config is handled in StandardOptions.set_tracing().
        """
        if self._has_env_disable_w3c_sampled_flag_inheritance():
            self.disable_w3c_sampled_flag_inheritance = is_truthy(
                os.environ["INSTANA_TRACING_DISABLE_W3C_SAMPLED_FLAG_INHERITANCE"]
            )
        elif "INSTANA_CONFIG_PATH" in os.environ:
            self.disable_w3c_sampled_flag_inheritance = (
                get_disable_w3c_sampled_flag_inheritance_from_yaml()
            )

    def set_disable_trace_configurations(self) -> None:
        disabled_spans = []
        enabled_spans = []

        # The precedence is as follows:
        # environment variables > in-code (local) config > agent config (configuration.yaml)
        # For the env vars: INSTANA_TRACING_DISABLE > INSTANA_CONFIG_PATH
        if "INSTANA_TRACING_DISABLE" in os.environ:
            disabled_spans, enabled_spans = get_disable_trace_configurations_from_env()
        elif "INSTANA_CONFIG_PATH" in os.environ:
            disabled_spans, enabled_spans = get_disable_trace_configurations_from_yaml()
        else:
            # In-code (local) config
            # The agent config (configuration.yaml) is handled in StandardOptions.set_disable_tracing()
            disabled_spans, enabled_spans = (
                get_disable_trace_configurations_from_local()
            )

        self.disabled_spans.extend(disabled_spans)
        self.enabled_spans.extend(enabled_spans)

    def set_span_filter_configurations(self) -> None:
        # The precedence is as follows:
        # environment variables > in-code configuration >
        # > agent config (configuration.yaml) > default value
        if any(
            k.startswith("INSTANA_TRACING_FILTER_") and os.environ[k]
            for k in os.environ
        ):
            # Check for new span filtering env vars (only if at least one has a non-empty value)
            parsed_filter = parse_filter_rules_env_vars()
            if parsed_filter["exclude"] or parsed_filter["include"]:
                self.span_filters = parsed_filter
        elif "INSTANA_CONFIG_PATH" in os.environ:
            self.span_filters = parse_filter_rules_yaml(
                os.environ["INSTANA_CONFIG_PATH"]
            )
        elif isinstance(config.get("tracing"), dict) and "filter" in config["tracing"]:
            self.span_filters = parse_filter_rules(
                config["tracing"]["filter"],
            )

        self._add_instana_agent_span_filter()

    def is_span_disabled(self, category=None, span_type=None) -> bool:
        """
        Check if a span is disabled based on its category and type.

        Args:
            category (str): The span category (e.g., "logging", "databases")
            span_type (str): The span type (e.g., "redis", "kafka")

        Returns:
            bool: True if the span is disabled, False otherwise
        """
        # If span_type is provided, check if it's disabled
        if span_type and span_type in self.disabled_spans:
            return True

        # If category is provided directly, check if it's disabled
        if category and category in self.disabled_spans:
            return True

        # If span_type is provided but not explicitly configured,
        # check if its parent category is disabled. Also check for the precedence rules
        if span_type and span_type in SPAN_TYPE_TO_CATEGORY:
            parent_category = SPAN_TYPE_TO_CATEGORY[span_type]
            if (
                parent_category in self.disabled_spans
                and span_type not in self.enabled_spans
            ):
                return True

        # Default: not disabled
        return False

    def get_stack_trace_config(self, span_name: str) -> tuple[str, int]:
        """
        Get stack trace configuration for a specific span type.
        Technology-specific configuration overrides global configuration.

        Args:
            span_name: The name of the span (e.g., "kafka-producer", "redis", "mysql")

        Returns:
            Tuple of (level, length) where:
            - level: "all", "error", or "none"
            - length: positive integer (1-40)
        """
        # Start with global defaults
        level = self.stack_trace_level
        length = self.stack_trace_length

        # Check for technology-specific overrides
        # Extract base technology name from span name
        # Examples: "kafka-producer" -> "kafka", "mysql" -> "mysql"
        tech_name = span_name.split("-")[0] if "-" in span_name else span_name

        if tech_name in self.stack_trace_technology_config:
            tech_config = self.stack_trace_technology_config[tech_name]
            level = tech_config.get("level", level)
            length = tech_config.get("length", length)

        return level, length


class StandardOptions(BaseOptions):
    """The options class used when running directly on a host/node with an Instana agent"""

    AGENT_DEFAULT_HOST = "localhost"
    AGENT_DEFAULT_PORT = 42699
    DEFAULT_POLL_RATE = 1
    VALID_POLL_RATES = [1, 5, 10, 20, 30, 60, 120, 180, 240, 300, 360, 420, 480, 540, 600]

    def __init__(self, **kwds: dict[str, Any]) -> None:
        super(StandardOptions, self).__init__()

        self.agent_host = os.environ.get("INSTANA_AGENT_HOST", self.AGENT_DEFAULT_HOST)
        self.agent_port = os.environ.get("INSTANA_AGENT_PORT", self.AGENT_DEFAULT_PORT)
        self.poll_rate = self.DEFAULT_POLL_RATE

        if not isinstance(self.agent_port, int):
            self.agent_port = int(self.agent_port)

    def set_secrets(self, secrets: dict[str, Union[str, list[str]]]) -> None:
        """
        Set the secret option from the agent config.
        @param secrets: dictionary of secrets
        @return: None
        """
        self.secrets_matcher = secrets["matcher"]
        self.secrets_list = secrets["list"]

    def set_extra_headers(self, extra_headers: list[str]) -> None:
        """
        Set the extra headers option from the agent config, which uses the legacy configuration setting.
        @param extra_headers: dictionary of headers
        @return: None
        """
        if self.extra_http_headers is None:
            self.extra_http_headers = extra_headers
        else:
            self.extra_http_headers.extend(extra_headers)
        logger.info(
            f"Will also capture these custom headers: {self.extra_http_headers}"
        )

    def set_tracing(self, tracing: dict[str, Any]) -> None:
        """
        Set tracing options from the agent config.
        @param tracing: tracing configuration dictionary
        @return: None
        """
        if "filter" in tracing and not self._has_high_priority_span_filter_source():
            self._apply_agent_filter_config(tracing["filter"])

        if "kafka" in tracing:
            self._apply_agent_kafka_config(tracing["kafka"])

        if "extra-http-headers" in tracing:
            self.extra_http_headers = tracing["extra-http-headers"]

        # Handle span disabling configuration
        if "disable" in tracing:
            self.set_disable_tracing(tracing["disable"])

        # Handle stack trace configuration from agent config
        self.set_stack_trace_from_agent(tracing)

        self._apply_agent_disable_server_timing(tracing)
        self._apply_agent_disable_w3c_sampled_flag_inheritance(tracing)

        # HTTP exit 4xx classification — only apply if env var didn't already set it
        if "http" in tracing and not self._has_env_http_exit_classification():
            self._apply_agent_http_exit_classification(tracing["http"])

    def _apply_agent_disable_server_timing(self, tracing: dict[str, Any]) -> None:
        """
        Apply tracing.global.disable-server-timing from agent config (lowest
        priority: the environment variable and the YAML file take precedence).
        """
        global_config = tracing.get("global")
        if (
            not self._has_env_disable_server_timing()
            and "INSTANA_CONFIG_PATH" not in os.environ
            and isinstance(global_config, dict)
            and "disable-server-timing" in global_config
        ):
            self.disable_server_timing = is_truthy(
                global_config["disable-server-timing"]
            )

    def _apply_agent_disable_w3c_sampled_flag_inheritance(
        self, tracing: dict[str, Any]
    ) -> None:
        """
        Apply disable-w3c-sampled-flag-inheritance from the agent config.

        This has the lowest priority: the environment variable and the YAML file
        take precedence.

        :param tracing: tracing configuration dictionary from the agent.
        """
        global_config = tracing.get("global")
        if (
            not self._has_env_disable_w3c_sampled_flag_inheritance()
            and "INSTANA_CONFIG_PATH" not in os.environ
            and isinstance(global_config, dict)
            and "disable-w3c-sampled-flag-inheritance" in global_config
        ):
            self.disable_w3c_sampled_flag_inheritance = is_truthy(
                global_config["disable-w3c-sampled-flag-inheritance"]
            )

    def _apply_agent_filter_config(self, filter_config: dict[str, Any]) -> None:
        """Apply span filter rules from agent config."""
        parsed = parse_filter_rules(filter_config)
        for policy in ("exclude", "include"):
            rules = parsed.get(policy, [])
            if rules:
                if policy not in self.span_filters:
                    self.span_filters[policy] = []
                self.span_filters[policy].extend(rules)

    def _apply_agent_kafka_config(
        self, kafka_config: dict[str, Union[str, bool]]
    ) -> None:
        """Apply Kafka tracing configuration from agent config."""
        no_env_override = "INSTANA_KAFKA_TRACE_CORRELATION" not in os.environ
        no_code_override = not (
            isinstance(config.get("tracing"), dict) and "kafka" in config["tracing"]
        )
        if no_env_override and no_code_override and "trace-correlation" in kafka_config:
            self.kafka_trace_correlation = is_truthy(
                kafka_config.get("trace-correlation", True)
            )

        if kafka_config.get("header-format") == "binary":
            logger.warning(
                "Binary header format for Kafka is deprecated. Please use string header format."
            )

    def _has_env_http_exit_classification(self) -> bool:
        """Return True if env vars have already configured HTTP exit 4xx classification."""
        return (
            "INSTANA_TRACING_HTTP_EXIT_CLASSIFY_AS_ERRORS" in os.environ
            or "INSTANA_TRACING_HTTP_EXIT_CLASSIFY_ALL_4XX_AS_ERRORS" in os.environ
        )

    def _apply_agent_http_exit_classification(
        self, http_config: dict[str, Any]
    ) -> None:
        """Apply HTTP exit 4xx classification from agent config (lowest priority)."""
        exit_cfg = http_config.get("exit", {})
        if not isinstance(exit_cfg, dict):
            return

        classify_as_errors = exit_cfg.get("classify-as-errors")
        if classify_as_errors is not None:
            codes = []
            for code in classify_as_errors:
                if isinstance(code, int) and 400 <= code <= 499:
                    codes.append(code)
                else:
                    logger.warning(
                        "Ignoring invalid value in agent config"
                        f" tracing.http.exit.classify-as-errors: {code}"
                    )
            if codes:
                self.http_exit_classify_as_errors = codes
            return

        classify_all = exit_cfg.get("classify-all-4xx-as-errors")
        if classify_all is not None:
            if isinstance(classify_all, bool):
                self.http_exit_classify_all_4xx_as_errors = classify_all
            else:
                logger.warning(
                    "Ignoring non-boolean value in agent config"
                    f" tracing.http.exit.classify-all-4xx-as-errors: {classify_all}"
                )

    def _has_high_priority_span_filter_source(self) -> bool:
        """Return True if a higher-priority span filter source (env var, YAML, or in-code config)
        has already been configured, in which case the agent-provided filter should be ignored."""
        return (
            any(
                k.startswith("INSTANA_TRACING_FILTER_") and os.environ[k]
                for k in os.environ
            )
            or "INSTANA_CONFIG_PATH" in os.environ
            or (
                isinstance(config.get("tracing"), dict)
                and "filter" in config["tracing"]
            )
        )

    def _should_apply_agent_global_config(self) -> bool:
        """Check if agent global config should be applied (lowest priority)."""
        has_env_vars = (
            "INSTANA_STACK_TRACE" in os.environ
            or "INSTANA_STACK_TRACE_LENGTH" in os.environ
        )
        has_yaml_config = "INSTANA_CONFIG_PATH" in os.environ
        has_in_code_config = (
            isinstance(config.get("tracing"), dict)
            and "global" in config["tracing"]
            and (
                "stack_trace" in config["tracing"]["global"]
                or "stack_trace_length" in config["tracing"]["global"]
            )
        )
        return not (has_env_vars or has_yaml_config or has_in_code_config)

    def _apply_agent_global_stack_trace_config(
        self, global_config: dict[str, Any]
    ) -> None:
        """Apply global stack trace configuration from agent config."""
        if "stack-trace" in global_config and (
            validated_level := validate_stack_trace_level(
                global_config["stack-trace"], "in agent config"
            )
        ):
            self.stack_trace_level = validated_level

        if "stack-trace-length" in global_config and (
            validated_length := validate_stack_trace_length(
                global_config["stack-trace-length"], "in agent config"
            )
        ):
            self.stack_trace_length = validated_length

    def _apply_agent_tech_stack_trace_config(self, tracing: dict[str, Any]) -> None:
        """Apply technology-specific stack trace configuration from agent config."""
        for tech_name, tech_config in tracing.items():
            if tech_name == "global" or not isinstance(tech_config, dict):
                continue

            tech_stack_config = parse_technology_stack_trace_config(
                tech_config,
                level_key="stack-trace",
                length_key="stack-trace-length",
                tech_name=tech_name,
            )

            if tech_stack_config:
                self.stack_trace_technology_config[tech_name] = tech_stack_config

    def set_stack_trace_from_agent(self, tracing: dict[str, Any]) -> None:
        """
        Set stack trace configuration from agent config (configuration.yaml).
        Only applies if not already set by higher priority sources.

        @param tracing: tracing configuration dictionary from agent
        """
        # Apply global config if no higher priority source exists
        if self._should_apply_agent_global_config() and "global" in tracing:
            self._apply_agent_global_stack_trace_config(tracing["global"])

        # Apply technology-specific config if not already set by YAML or in-code config
        if not self.stack_trace_technology_config:
            self._apply_agent_tech_stack_trace_config(tracing)

    def set_disable_tracing(self, tracing_config: Sequence[dict[str, Any]]) -> None:
        # The precedence is as follows:
        # environment variables > in-code (local) config > agent config (configuration.yaml)
        if (
            "INSTANA_TRACING_DISABLE" not in os.environ
            and "INSTANA_CONFIG_PATH" not in os.environ
            and not (
                isinstance(config.get("tracing"), dict)
                and "disable" in config["tracing"]
            )
        ):
            # agent config (configuration.yaml)
            disabled_spans, enabled_spans = parse_span_disabling(tracing_config)
            self.disabled_spans.extend(disabled_spans)
            self.enabled_spans.extend(enabled_spans)

    def set_poll_rate(self, plugin_config: dict[str, Any]) -> None:
        """Set poll rate from agent plugin configuration.

        Normalizes the received value to the nearest valid poll rate in
        VALID_POLL_RATES, matching the behaviour of Java PollRateUtil.
        """
        poll_rate_value = plugin_config.get("poll_rate")
        if poll_rate_value is None:
            return

        try:
            poll_rate = int(poll_rate_value)
        except (ValueError, TypeError):
            logger.debug(
                f"Invalid poll_rate type, defaulting to {self.DEFAULT_POLL_RATE}"
            )
            self.poll_rate = self.DEFAULT_POLL_RATE
            return

        if poll_rate <= 0:
            self.poll_rate = self.DEFAULT_POLL_RATE
            logger.warning(
                f"Invalid poll_rate value {poll_rate}, defaulting to {self.DEFAULT_POLL_RATE}"
            )
            return

        self.poll_rate = min(self.VALID_POLL_RATES, key=lambda x: abs(x - poll_rate))
        logger.debug(
            f"Poll rate set to {self.poll_rate} seconds from agent configuration"
        )

    def set_from(self, res_data: dict[str, Any]) -> None:
        """
        Set the source identifiers given to use by the Instana Host agent.
        @param res_data: source identifiers provided as announce response
        @return: None
        """
        if not res_data or not isinstance(res_data, dict):
            logger.debug(f"options.set_from: Wrong data type - {type(res_data)}")
            return

        # Extract poll_rate from plugin.python.poll_rate
        if "plugin" in res_data and isinstance(res_data["plugin"], dict):
            python_plugin = res_data["plugin"].get("python")
            if isinstance(python_plugin, dict):
                self.set_poll_rate(python_plugin)

        if "secrets" in res_data:
            self.set_secrets(res_data["secrets"])

        if "tracing" in res_data:
            self.set_tracing(res_data["tracing"])
        else:
            # Rely on extra headers if no tracing configuration comes from the agent
            if "extraHeaders" in res_data:
                self.set_extra_headers(res_data["extraHeaders"])


class ServerlessOptions(BaseOptions):
    """Base class for serverless environments.  Holds settings common to all serverless environments."""

    def __init__(self, **kwds: dict[str, Any]) -> None:
        super(ServerlessOptions, self).__init__()

        self.agent_key = os.environ.get("INSTANA_AGENT_KEY", None)
        self.endpoint_url = os.environ.get("INSTANA_ENDPOINT_URL", None)

        # Remove any trailing slash (if any)
        if self.endpoint_url is not None and self.endpoint_url[-1] == "/":
            self.endpoint_url = self.endpoint_url[:-1]

        self.ssl_verify = "INSTANA_DISABLE_CA_CHECK" not in os.environ

        proxy = os.environ.get("INSTANA_ENDPOINT_PROXY", None)
        self.endpoint_proxy = {"https": proxy} if proxy else {}

        timeout_in_ms = os.environ.get("INSTANA_TIMEOUT", None)
        if timeout_in_ms is None:
            self.timeout = 0.8
        else:
            # Convert the value from milliseconds to seconds for the requests package
            try:
                self.timeout = int(timeout_in_ms) / 1000
            except ValueError:
                logger.warning(
                    f"Likely invalid INSTANA_TIMEOUT={timeout_in_ms} value.  Using default."
                )
                logger.warning(
                    "INSTANA_TIMEOUT should specify timeout in milliseconds.  See "
                    "https://www.instana.com/docs/reference/environment_variables/#serverless-monitoring"
                )
                self.timeout = 0.8

        value = os.environ.get("INSTANA_LOG_LEVEL", None)
        if value is not None:
            self._apply_log_level(value)

    def _apply_log_level(self, value: str) -> None:
        """Set log_level from a raw INSTANA_LOG_LEVEL string."""
        _LOG_LEVELS = {
            "debug": logging.DEBUG,
            "info": logging.INFO,
            "warn": logging.WARNING,
            "warning": logging.WARNING,
            "error": logging.ERROR,
        }
        try:
            level = _LOG_LEVELS.get(value.lower())
            if level is not None:
                self.log_level = level
            else:
                logger.warning(f"Unknown INSTANA_LOG_LEVEL specified: {value}")
        except Exception:
            logger.debug("BaseAgent.update_log_level: ", exc_info=True)


class AWSLambdaOptions(ServerlessOptions):
    """Options class for AWS Lambda.  Holds settings specific to AWS Lambda."""

    def __init__(self, **kwds: dict[str, Any]) -> None:
        super(AWSLambdaOptions, self).__init__()


class AWSFargateOptions(ServerlessOptions):
    """Options class for AWS Fargate.  Holds settings specific to AWS Fargate."""

    def __init__(self, **kwds: dict[str, Any]) -> None:
        super(AWSFargateOptions, self).__init__()

        self.tags = None
        tag_list = os.environ.get("INSTANA_TAGS", None)
        if tag_list is not None:
            try:
                self.tags = dict()
                tags = tag_list.split(",")
                for tag_and_value in tags:
                    parts = tag_and_value.split("=")
                    length = len(parts)
                    if length == 1:
                        self.tags[parts[0]] = None
                    elif length == 2:
                        self.tags[parts[0]] = parts[1]
            except Exception:
                logger.debug(f"Error parsing INSTANA_TAGS env var: {tag_list}")

        self.zone = os.environ.get("INSTANA_ZONE", None)


class EKSFargateOptions(AWSFargateOptions):
    """Options class for EKS Pods on AWS Fargate. Holds settings specific to EKS Pods on AWS Fargate."""

    def __init__(self, **kwds: dict[str, Any]) -> None:
        super(EKSFargateOptions, self).__init__()


class GCROptions(ServerlessOptions):
    """Options class for Google Cloud Run.  Holds settings specific to Google Cloud Run."""

    def __init__(self, **kwds: dict[str, Any]) -> None:
        super(GCROptions, self).__init__()
