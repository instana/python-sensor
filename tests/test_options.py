# (c) Copyright IBM Corp. 2025

import logging
import os
from collections.abc import Generator
from typing import Optional

import pytest
from mock import patch

from instana.configurator import config
from instana.options import (
    AWSFargateOptions,
    AWSLambdaOptions,
    BaseOptions,
    EKSFargateOptions,
    GCROptions,
    ServerlessOptions,
    StandardOptions,
)

INTERNAL_SPAN_FILTERS = [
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
]


class TestBaseOptions:
    @pytest.fixture(autouse=True)
    def _resource(self) -> Generator[None, None, None]:
        self.base_options = None
        yield
        if "tracing" in config:
            del config["tracing"]

    def test_base_options(self) -> None:
        if "INSTANA_DEBUG" in os.environ:
            del os.environ["INSTANA_DEBUG"]
        for key in list(os.environ.keys()):
            if key.startswith("INSTANA_TRACING_FILTER_"):
                del os.environ[key]
        self.base_options = BaseOptions()

        assert not self.base_options.debug
        assert self.base_options.log_level == logging.WARN
        assert not self.base_options.extra_http_headers
        assert not self.base_options.allow_exit_as_root
        assert self.base_options.span_filters == {"exclude": INTERNAL_SPAN_FILTERS}
        assert self.base_options.kafka_trace_correlation
        assert self.base_options.secrets_matcher == "contains-ignore-case"
        assert self.base_options.secrets_list == ["key", "pass", "secret"]
        assert not self.base_options.secrets
        assert self.base_options.disabled_spans == []
        assert self.base_options.enabled_spans == []

    def test_base_options_with_config(self) -> None:
        config["tracing"] = {
            "filter": {
                "exclude": [
                    {
                        "name": "service1",
                        "attributes": [
                            {
                                "key": "service",
                                "values": ["service1"],
                                "match_type": "strict",
                            }
                        ],
                    },
                    {
                        "name": "service3",
                        "attributes": [
                            {
                                "key": "method",
                                "values": ["method1", "method2"],
                                "match_type": "strict",
                            }
                        ],
                    },
                ]
            },
            "kafka": {"trace_correlation": True},
        }
        self.base_options = BaseOptions()
        assert self.base_options.span_filters == {
            "exclude": [
                {
                    "name": "service1",
                    "attributes": [
                        {
                            "key": "service",
                            "values": ["service1"],
                            "match_type": "strict",
                        }
                    ],
                    "suppression": True,
                },
                {
                    "name": "service3",
                    "attributes": [
                        {
                            "key": "method",
                            "values": ["method1", "method2"],
                            "match_type": "strict",
                        }
                    ],
                    "suppression": True,
                },
                *INTERNAL_SPAN_FILTERS,
            ],
            "include": [],
        }
        assert self.base_options.kafka_trace_correlation

    @patch.dict(
        os.environ,
        {
            "INSTANA_DEBUG": "true",
            "INSTANA_EXTRA_HTTP_HEADERS": "SOMETHING;HERE",
            "INSTANA_TRACING_FILTER_EXCLUDE_SERVICE1_ATTRIBUTES": "type;service1;strict",
            "INSTANA_TRACING_FILTER_EXCLUDE_SERVICE2_ATTRIBUTES": "type;service2;strict",
            "INSTANA_SECRETS": "secret1:username,password",
            "INSTANA_TRACING_DISABLE": "logging, redis,kafka",
        },
    )
    def test_base_options_with_env_vars(self) -> None:
        self.base_options = BaseOptions()
        assert self.base_options.log_level == logging.DEBUG
        assert self.base_options.debug

        assert self.base_options.extra_http_headers == ["something", "here"]

        assert self.base_options.span_filters == {
            "include": [],
            "exclude": [
                {
                    "name": "SERVICE1",
                    "attributes": [
                        {"key": "type", "values": ["service1"], "match_type": "strict"}
                    ],
                    "suppression": True,
                },
                {
                    "name": "SERVICE2",
                    "attributes": [
                        {"key": "type", "values": ["service2"], "match_type": "strict"}
                    ],
                    "suppression": True,
                },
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
            ],
        }

        assert self.base_options.secrets_matcher == "secret1"
        assert self.base_options.secrets_list == ["username", "password"]

        assert "logging" in self.base_options.disabled_spans
        assert "redis" in self.base_options.disabled_spans
        assert "kafka" in self.base_options.disabled_spans
        assert len(self.base_options.enabled_spans) == 0

    @patch.dict(
        os.environ,
        {"INSTANA_CONFIG_PATH": "tests/util/test_configuration-1.yaml"},
    )
    def test_base_options_with_endpoint_file(self) -> None:
        self.base_options = BaseOptions()
        assert self.base_options.span_filters == {
            "include": [
                {
                    "name": "Kafka Producer",
                    "attributes": [
                        {"key": "type", "values": ["kafka"], "match_type": "strict"},
                        {"key": "kind", "values": ["exit"], "match_type": "strict"},
                        {
                            "key": "kafka.service",
                            "values": ["topic"],
                            "match_type": "contains",
                        },
                    ],
                    "suppression": None,
                }
            ],
            "exclude": [
                {
                    "name": "Redis",
                    "attributes": [
                        {"key": "command", "values": ["get"], "match_type": "strict"},
                        {"key": "get", "values": ["type"], "match_type": "strict"},
                    ],
                    "suppression": True,
                },
                {
                    "name": "DynamoDB",
                    "attributes": [
                        {"key": "op", "values": ["query"], "match_type": "strict"}
                    ],
                    "suppression": True,
                },
                {
                    "name": "Kafka",
                    "attributes": [
                        {
                            "key": "kafka.access",
                            "values": ["consume", "send", "produce"],
                            "match_type": "contains",
                        },
                        {
                            "key": "kafka.service",
                            "values": ["span-topic", "topic1", "topic2"],
                            "match_type": "strict",
                        },
                        {
                            "key": "kafka.access",
                            "values": ["*"],
                            "match_type": "strict",
                        },
                    ],
                    "suppression": True,
                },
                {
                    "name": "Protocols Category",
                    "suppression": True,
                    "attributes": [
                        {
                            "key": "category",
                            "values": ["protocols"],
                            "match_type": "strict",
                        }
                    ],
                },
                {
                    "name": "Entry Span Kind",
                    "suppression": True,
                    "attributes": [
                        {
                            "key": "kind",
                            "values": ["intermediate"],
                            "match_type": "strict",
                        }
                    ],
                },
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
            ],
        }
        del self.base_options

    @patch.dict(
        os.environ,
        {
            "INSTANA_TRACING_FILTER_EXCLUDE_SERVICE1_ATTRIBUTES": "type;env_service1;strict",
            "INSTANA_TRACING_FILTER_EXCLUDE_SERVICE2_ATTRIBUTES": "type;env_service2.method1,env_service2.method2;strict",
            "INSTANA_KAFKA_TRACE_CORRELATION": "false",
            "INSTANA_TRACING_DISABLE": "logging,redis, kafka",
        },
    )
    def test_set_trace_configurations_by_env_variable(self) -> None:
        # The priority is as follows:
        # environment variables > in-code configuration >
        # > agent config (configuration.yaml) > default value

        # in-code configuration
        config["tracing"] = {}
        config["tracing"]["filter"] = "config_service1;config_service2:method1,method2"
        config["tracing"]["kafka"] = {"trace_correlation": True}
        config["tracing"]["disable"] = [{"databases": True}]

        # agent config (configuration.yaml)
        test_tracing = {
            "filter": "service1;service2:method1,method2",
            "disable": [
                {"messaging": True},
            ],
        }

        # Setting by env variable
        self.base_options = StandardOptions()
        self.base_options.set_tracing(test_tracing)

        assert self.base_options.span_filters == {
            "include": [],
            "exclude": [
                {
                    "name": "SERVICE1",
                    "attributes": [
                        {
                            "key": "type",
                            "values": ["env_service1"],
                            "match_type": "strict",
                        }
                    ],
                    "suppression": True,
                },
                {
                    "name": "SERVICE2",
                    "attributes": [
                        {
                            "key": "type",
                            "values": ["env_service2.method1", "env_service2.method2"],
                            "match_type": "strict",
                        }
                    ],
                    "suppression": True,
                },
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
            ],
        }
        assert not self.base_options.kafka_trace_correlation

        # Check disabled_spans list
        assert "logging" in self.base_options.disabled_spans
        assert "redis" in self.base_options.disabled_spans
        assert "kafka" in self.base_options.disabled_spans
        assert "databases" not in self.base_options.disabled_spans
        assert "messaging" not in self.base_options.disabled_spans
        assert len(self.base_options.enabled_spans) == 0

    @patch.dict(
        os.environ,
        {
            "INSTANA_KAFKA_TRACE_CORRELATION": "false",
            "INSTANA_CONFIG_PATH": "tests/util/test_configuration-1.yaml",
        },
    )
    def test_set_trace_configurations_by_in_code_configuration(self) -> None:
        # The priority is as follows:
        # environment variables (INSTANA_CONFIG_PATH) > in-code configuration > agent config (configuration.yaml) > default value

        # in-code configuration
        config["tracing"] = {}
        config["tracing"]["filter"] = "config_service1;config_service2:method1,method2"
        config["tracing"]["kafka"] = {"trace_correlation": True}
        config["tracing"]["disable"] = [{"databases": True}]

        # agent config (configuration.yaml)
        test_tracing = {
            "filter": "service1;service2:method1,method2",
            "disable": [
                {"messaging": True},
            ],
        }

        self.base_options = StandardOptions()
        self.base_options.set_tracing(test_tracing)

        assert self.base_options.span_filters == {
            "include": [
                {
                    "name": "Kafka Producer",
                    "attributes": [
                        {"key": "type", "values": ["kafka"], "match_type": "strict"},
                        {"key": "kind", "values": ["exit"], "match_type": "strict"},
                        {
                            "key": "kafka.service",
                            "values": ["topic"],
                            "match_type": "contains",
                        },
                    ],
                    "suppression": None,
                }
            ],
            "exclude": [
                {
                    "name": "Redis",
                    "attributes": [
                        {"key": "command", "values": ["get"], "match_type": "strict"},
                        {"key": "get", "values": ["type"], "match_type": "strict"},
                    ],
                    "suppression": True,
                },
                {
                    "name": "DynamoDB",
                    "attributes": [
                        {"key": "op", "values": ["query"], "match_type": "strict"}
                    ],
                    "suppression": True,
                },
                {
                    "name": "Kafka",
                    "attributes": [
                        {
                            "key": "kafka.access",
                            "values": ["consume", "send", "produce"],
                            "match_type": "contains",
                        },
                        {
                            "key": "kafka.service",
                            "values": ["span-topic", "topic1", "topic2"],
                            "match_type": "strict",
                        },
                        {
                            "key": "kafka.access",
                            "values": ["*"],
                            "match_type": "strict",
                        },
                    ],
                    "suppression": True,
                },
                {
                    "name": "Protocols Category",
                    "suppression": True,
                    "attributes": [
                        {
                            "key": "category",
                            "values": ["protocols"],
                            "match_type": "strict",
                        }
                    ],
                },
                {
                    "name": "Entry Span Kind",
                    "suppression": True,
                    "attributes": [
                        {
                            "key": "kind",
                            "values": ["intermediate"],
                            "match_type": "strict",
                        }
                    ],
                },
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
            ],
        }

        # Check disabled_spans list
        assert "databases" in self.base_options.disabled_spans
        assert "logging" in self.base_options.disabled_spans
        assert "redis" not in self.base_options.disabled_spans
        assert "kafka" not in self.base_options.disabled_spans
        assert "messaging" not in self.base_options.disabled_spans
        assert "redis" in self.base_options.enabled_spans

    def test_set_trace_configurations_by_in_code_variable(self) -> None:
        config["tracing"] = {}
        config["tracing"]["filter"] = {
            "exclude": [
                {
                    "name": "config_service1",
                    "attributes": [
                        {
                            "key": "service",
                            "values": ["config_service1"],
                            "match_type": "strict",
                        }
                    ],
                },
                {
                    "name": "config_service2",
                    "attributes": [
                        {
                            "key": "method",
                            "values": ["method1", "method2"],
                            "match_type": "strict",
                        }
                    ],
                },
            ]
        }
        config["tracing"]["kafka"] = {"trace_correlation": True}
        test_tracing = {
            "filter": {
                "exclude": [
                    {
                        "name": "service1",
                        "attributes": [
                            {
                                "key": "service",
                                "values": ["service1"],
                                "match_type": "strict",
                            }
                        ],
                    },
                ]
            }
        }

        self.base_options = StandardOptions()
        self.base_options.set_tracing(test_tracing)

        assert self.base_options.span_filters == {
            "exclude": [
                {
                    "name": "config_service1",
                    "attributes": [
                        {
                            "key": "service",
                            "values": ["config_service1"],
                            "match_type": "strict",
                        }
                    ],
                    "suppression": True,
                },
                {
                    "name": "config_service2",
                    "attributes": [
                        {
                            "key": "method",
                            "values": ["method1", "method2"],
                            "match_type": "strict",
                        }
                    ],
                    "suppression": True,
                },
                *INTERNAL_SPAN_FILTERS,
            ],
            "include": [],
        }
        assert self.base_options.kafka_trace_correlation

    def test_set_trace_configurations_by_agent_configuration(self) -> None:
        test_tracing = {
            "filter": {
                "exclude": [
                    {
                        "name": "service1",
                        "attributes": [
                            {
                                "key": "service",
                                "values": ["service1"],
                                "match_type": "strict",
                            }
                        ],
                    },
                    {
                        "name": "service2",
                        "attributes": [
                            {
                                "key": "method",
                                "values": ["method1", "method2"],
                                "match_type": "strict",
                            }
                        ],
                    },
                ]
            },
            "trace-correlation": True,
            "disable": [
                {
                    "messaging": True,
                    "logging": True,
                    "kafka": False,
                },
            ],
        }

        self.base_options = StandardOptions()
        self.base_options.set_tracing(test_tracing)

        # Agent filter rules are appended after the internal filters (no high-priority source set).
        agent_exclude = [
            {
                "name": "service1",
                "suppression": True,
                "attributes": [
                    {"key": "service", "values": ["service1"], "match_type": "strict"}
                ],
            },
            {
                "name": "service2",
                "suppression": True,
                "attributes": [
                    {
                        "key": "method",
                        "values": ["method1", "method2"],
                        "match_type": "strict",
                    }
                ],
            },
        ]
        assert self.base_options.span_filters == {
            "exclude": INTERNAL_SPAN_FILTERS + agent_exclude
        }
        assert self.base_options.kafka_trace_correlation

        # Check disabled_spans list
        assert "databases" not in self.base_options.disabled_spans
        assert "logging" in self.base_options.disabled_spans
        assert "messaging" in self.base_options.disabled_spans
        assert "kafka" in self.base_options.enabled_spans

    def test_set_trace_configurations_by_default(self) -> None:
        self.base_options = StandardOptions()
        self.base_options.set_tracing({})

        assert self.base_options.span_filters == {"exclude": INTERNAL_SPAN_FILTERS}
        assert self.base_options.kafka_trace_correlation
        assert len(self.base_options.disabled_spans) == 0
        assert len(self.base_options.enabled_spans) == 0

    @patch.dict(
        os.environ,
        {"INSTANA_TRACING_DISABLE": "true"},
    )
    def test_set_trace_configurations_disable_all_tracing(self) -> None:
        self.base_options = BaseOptions()

        # All categories should be disabled
        assert "logging" in self.base_options.disabled_spans
        assert "databases" in self.base_options.disabled_spans
        assert "messaging" in self.base_options.disabled_spans
        assert "protocols" in self.base_options.disabled_spans

        # Check is_span_disabled method
        assert self.base_options.is_span_disabled(category="logging")
        assert self.base_options.is_span_disabled(category="databases")
        assert self.base_options.is_span_disabled(span_type="redis")

    @patch.dict(
        os.environ,
        {
            "INSTANA_CONFIG_PATH": "tests/util/test_configuration-1.yaml",
        },
    )
    def test_set_trace_configurations_disable_local_yaml(self) -> None:
        self.base_options = BaseOptions()

        # All categories should be disabled
        assert "logging" in self.base_options.disabled_spans
        assert "databases" in self.base_options.disabled_spans
        assert "redis" not in self.base_options.disabled_spans
        assert "redis" in self.base_options.enabled_spans

        # Check is_span_disabled method
        assert self.base_options.is_span_disabled(category="logging")
        assert self.base_options.is_span_disabled(category="databases")
        assert not self.base_options.is_span_disabled(span_type="redis")

    def test_is_span_disabled_method(self) -> None:
        self.base_options = BaseOptions()

        # Default behavior - nothing disabled
        assert not self.base_options.is_span_disabled(category="logging")
        assert not self.base_options.is_span_disabled(span_type="redis")

        # Disable a category
        self.base_options.disabled_spans = ["databases"]
        assert not self.base_options.is_span_disabled(category="logging")
        assert self.base_options.is_span_disabled(category="databases")
        assert self.base_options.is_span_disabled(span_type="redis")
        assert self.base_options.is_span_disabled(span_type="mysql")

        # Test precedence rules
        self.base_options.enabled_spans = ["redis"]
        assert self.base_options.is_span_disabled(category="databases")
        assert self.base_options.is_span_disabled(span_type="mysql")
        assert not self.base_options.is_span_disabled(span_type="redis")

    @patch.dict(
        os.environ,
        {
            "INSTANA_TRACING_FILTER_EXCLUDE_KAFKA_ATTRIBUTES": "kafka.service;kafka;strict",
            "INSTANA_TRACING_FILTER_EXCLUDE_REDIS_ATTRIBUTES": "redis.command;SET,GET;contains",
            "INSTANA_TRACING_FILTER_INCLUDE_FOO_ATTRIBUTES": "http.url;foo;contains",
        },
    )
    def test_tracing_filter_environment_variables(self) -> None:
        self.base_options = StandardOptions()
        assert self.base_options.span_filters == {
            "include": [
                {
                    "name": "FOO",
                    "attributes": [
                        {"key": "http.url", "values": ["foo"], "match_type": "contains"}
                    ],
                    "suppression": None,
                }
            ],
            "exclude": [
                {
                    "name": "KAFKA",
                    "attributes": [
                        {
                            "key": "kafka.service",
                            "values": ["kafka"],
                            "match_type": "strict",
                        }
                    ],
                    "suppression": True,
                },
                {
                    "name": "REDIS",
                    "attributes": [
                        {
                            "key": "redis.command",
                            "values": ["SET", "GET"],
                            "match_type": "contains",
                        }
                    ],
                    "suppression": True,
                },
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
            ],
        }

    def test_asyncio_task_context_propagation_default(self) -> None:
        """INSTANA_ASYNCIO_TASK_CONTEXT_PROPAGATION is False by default."""
        self.base_options = BaseOptions()
        assert config["asyncio_task_context_propagation"]["enabled"] is False

    @patch.dict(os.environ, {"INSTANA_ASYNCIO_TASK_CONTEXT_PROPAGATION": "true"})
    def test_asyncio_task_context_propagation_enabled_via_env(self) -> None:
        """INSTANA_ASYNCIO_TASK_CONTEXT_PROPAGATION=true enables the flag."""
        self.base_options = BaseOptions()
        assert config["asyncio_task_context_propagation"]["enabled"] is True

    @patch.dict(os.environ, {"INSTANA_ASYNCIO_TASK_CONTEXT_PROPAGATION": "false"})
    def test_asyncio_task_context_propagation_disabled_via_env(self) -> None:
        """INSTANA_ASYNCIO_TASK_CONTEXT_PROPAGATION=false keeps the flag disabled."""
        self.base_options = BaseOptions()
        assert config["asyncio_task_context_propagation"]["enabled"] is False


class TestStandardOptions:
    @pytest.fixture(autouse=True)
    def _resource(self) -> Generator[None, None, None]:
        self.standart_options = None
        yield
        if "tracing" in config:
            del config["tracing"]

    def test_standard_options(self) -> None:
        self.standart_options = StandardOptions()

        assert self.standart_options.AGENT_DEFAULT_HOST == "localhost"
        assert self.standart_options.AGENT_DEFAULT_PORT == 42699

    def test_set_secrets(self) -> None:
        self.standart_options = StandardOptions()

        test_secrets = {"matcher": "sample-match", "list": ["sample", "list"]}
        self.standart_options.set_secrets(test_secrets)
        assert self.standart_options.secrets_matcher == "sample-match"
        assert self.standart_options.secrets_list == ["sample", "list"]

    def test_set_extra_headers(self) -> None:
        self.standart_options = StandardOptions()
        test_headers = {"header1": "sample-match", "header2": ["sample", "list"]}

        self.standart_options.set_extra_headers(test_headers)
        assert self.standart_options.extra_http_headers == test_headers

    def test_set_tracing(
        self,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        caplog.set_level(logging.DEBUG, logger="instana")
        self.standart_options = StandardOptions()

        test_tracing = {
            "filter": {
                "exclude": [
                    {
                        "name": "service1",
                        "attributes": [
                            {
                                "key": "service",
                                "values": ["service1"],
                                "match_type": "strict",
                            }
                        ],
                    },
                    {
                        "name": "service2",
                        "attributes": [
                            {
                                "key": "method",
                                "values": ["method1", "method2"],
                                "match_type": "strict",
                            }
                        ],
                    },
                ]
            },
            "kafka": {"trace-correlation": "false", "header-format": "binary"},
        }
        self.standart_options.set_tracing(test_tracing)

        # Agent filter rules are appended after the internal filters (no high-priority source set).
        expected_exclude = INTERNAL_SPAN_FILTERS + [
            {
                "name": "service1",
                "suppression": True,
                "attributes": [
                    {"key": "service", "values": ["service1"], "match_type": "strict"}
                ],
            },
            {
                "name": "service2",
                "suppression": True,
                "attributes": [
                    {
                        "key": "method",
                        "values": ["method1", "method2"],
                        "match_type": "strict",
                    }
                ],
            },
        ]
        assert self.standart_options.span_filters == {"exclude": expected_exclude}
        assert not self.standart_options.kafka_trace_correlation
        assert (
            "Binary header format for Kafka is deprecated. Please use string header format."
            in caplog.messages
        )
        assert not self.standart_options.extra_http_headers

    def test_set_tracing_with_span_disabling(self) -> None:
        self.standart_options = StandardOptions()

        test_tracing = {
            "disable": [{"logging": True}, {"redis": False}, {"databases": True}]
        }
        self.standart_options.set_tracing(test_tracing)

        # Check disabled_spans and enabled_spans lists
        assert "logging" in self.standart_options.disabled_spans
        assert "databases" in self.standart_options.disabled_spans
        assert "redis" in self.standart_options.enabled_spans

        # Check is_span_disabled method
        assert self.standart_options.is_span_disabled(category="logging")
        assert self.standart_options.is_span_disabled(category="databases")
        assert self.standart_options.is_span_disabled(span_type="mysql")
        assert not self.standart_options.is_span_disabled(span_type="redis")

    def test_set_from(self) -> None:
        self.standart_options = StandardOptions()
        test_res_data = {
            "secrets": {"matcher": "sample-match", "list": ["sample", "list"]},
            "tracing": {
                "filter": {
                    "exclude": [
                        {
                            "name": "service1",
                            "attributes": [
                                {
                                    "key": "service",
                                    "values": ["service1"],
                                    "match_type": "strict",
                                }
                            ],
                        },
                        {
                            "name": "service2",
                            "attributes": [
                                {
                                    "key": "method",
                                    "values": ["method1", "method2"],
                                    "match_type": "strict",
                                }
                            ],
                        },
                    ]
                }
            },
        }
        self.standart_options.set_from(test_res_data)

        assert (
            self.standart_options.secrets_matcher == test_res_data["secrets"]["matcher"]
        )
        assert self.standart_options.secrets_list == test_res_data["secrets"]["list"]
        # Agent filter rules are appended after the internal filters.
        agent_exclude = [
            {
                "name": "service1",
                "suppression": True,
                "attributes": [
                    {"key": "service", "values": ["service1"], "match_type": "strict"}
                ],
            },
            {
                "name": "service2",
                "suppression": True,
                "attributes": [
                    {
                        "key": "method",
                        "values": ["method1", "method2"],
                        "match_type": "strict",
                    }
                ],
            },
        ]
        assert self.standart_options.span_filters == {
            "exclude": INTERNAL_SPAN_FILTERS + agent_exclude
        }

        test_res_data2 = {
            "extraHeaders": {"header1": "sample-match", "header2": ["sample", "list"]},
        }
        self.standart_options.set_from(test_res_data2)

        assert (
            self.standart_options.extra_http_headers == test_res_data2["extraHeaders"]
        )

    def test_set_from_bool(
        self,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        caplog.set_level(logging.DEBUG, logger="instana")
        caplog.clear()

        self.standart_options = StandardOptions()
        self.standart_options.set_from(True)  # type: ignore[arg-type]

        assert len(caplog.messages) == 1
        assert len(caplog.records) == 1
        assert (
            "options.set_from: Wrong data type - <class 'bool'>" in caplog.messages[0]
        )

        assert self.standart_options.secrets_list == ["key", "pass", "secret"]
        assert self.standart_options.span_filters == {"exclude": INTERNAL_SPAN_FILTERS}
        assert not self.standart_options.extra_http_headers

    def test_default_poll_rate(self) -> None:
        """Test that default poll_rate is 1 second"""
        self.standart_options = StandardOptions()
        assert self.standart_options.poll_rate == 1

    @pytest.mark.parametrize(
        "poll_rate_value",
        [1, 5, 10, 60, 600],
    )
    def test_set_from_with_valid_poll_rate(
        self,
        poll_rate_value: int,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Test setting poll_rate from announce response — exact valid values are accepted as-is."""
        caplog.set_level(logging.DEBUG, logger="instana")
        caplog.clear()

        self.standart_options = StandardOptions()
        test_res_data = {"plugin": {"python": {"poll_rate": poll_rate_value}}}
        self.standart_options.set_from(test_res_data)

        assert self.standart_options.poll_rate == poll_rate_value
        assert (
            f"Poll rate set to {poll_rate_value} seconds from agent configuration"
            in caplog.messages
        )

    @pytest.mark.parametrize(
        "invalid_value,expected",
        [
            (0, 1),   # zero → default
            (-5, 1),  # negative → default
        ],
    )
    def test_set_from_with_invalid_poll_rate_defaults_to_1(
        self,
        invalid_value: int,
        expected: int,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Test that zero and negative poll_rate values default to 1."""
        caplog.set_level(logging.DEBUG, logger="instana")
        caplog.clear()

        self.standart_options = StandardOptions()
        test_res_data = {"plugin": {"python": {"poll_rate": invalid_value}}}
        self.standart_options.set_from(test_res_data)
        assert self.standart_options.poll_rate == expected
        assert (
            f"Invalid poll_rate value {invalid_value}, defaulting to 1"
            in caplog.messages
        )

    @pytest.mark.parametrize(
        "input_value,expected",
        [
            (3, 1),  # nearest to 1
            (7, 5),  # nearest to 5 (|7-5|=2 < |7-10|=3)
            (8, 10),  # nearest to 10
            (100, 120),  # nearest to 120 (|100-60|=40 > |100-120|=20)
            (700, 600),  # above max → clamp to 600
        ],
    )
    def test_set_from_with_non_exact_poll_rate_rounds_to_nearest(
        self,
        input_value: int,
        expected: int,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Test that non-exact values are rounded to the nearest valid poll rate."""
        caplog.set_level(logging.DEBUG, logger="instana")
        caplog.clear()

        self.standart_options = StandardOptions()
        test_res_data = {"plugin": {"python": {"poll_rate": input_value}}}
        self.standart_options.set_from(test_res_data)
        assert self.standart_options.poll_rate == expected
        assert (
            f"Poll rate set to {expected} seconds from agent configuration"
            in caplog.messages
        )

    @pytest.mark.parametrize(
        "invalid_type,expect_log",
        [
            ("invalid", True),
            (None, False),
        ],
    )
    def test_set_from_with_invalid_poll_rate_type(
        self,
        invalid_type: Optional[str],
        expect_log: bool,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Test that non-integer poll_rate values default to 1"""
        caplog.set_level(logging.DEBUG, logger="instana")
        caplog.clear()

        self.standart_options = StandardOptions()
        test_res_data = {"plugin": {"python": {"poll_rate": invalid_type}}}
        self.standart_options.set_from(test_res_data)
        assert self.standart_options.poll_rate == 1
        if expect_log:
            assert "Invalid poll_rate type, defaulting to 1" in caplog.messages

    def test_set_from_without_poll_rate(self) -> None:
        """Test that poll_rate remains default when not in response"""
        self.standart_options = StandardOptions()
        test_res_data = {
            "secrets": {"matcher": "sample-match", "list": ["sample", "list"]}
        }
        self.standart_options.set_from(test_res_data)
        assert self.standart_options.poll_rate == 1

    def test_set_from_with_poll_rate_and_other_config(
        self,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Test that poll_rate works alongside other configuration"""
        caplog.set_level(logging.DEBUG, logger="instana")
        caplog.clear()

        self.standart_options = StandardOptions()
        test_res_data = {
            "plugin": {"python": {"poll_rate": 5}},
            "secrets": {"matcher": "sample-match", "list": ["sample", "list"]},
            "tracing": {
                "filter": {
                    "exclude": [
                        {
                            "name": "service1",
                            "attributes": [
                                {
                                    "key": "service",
                                    "values": ["service1"],
                                    "match_type": "strict",
                                }
                            ],
                        }
                    ]
                }
            },
        }
        self.standart_options.set_from(test_res_data)

        assert self.standart_options.poll_rate == 5
        assert self.standart_options.secrets_matcher == "sample-match"
        assert self.standart_options.secrets_list == ["sample", "list"]
        assert "Poll rate set to 5 seconds from agent configuration" in caplog.messages


class TestServerlessOptions:
    @pytest.fixture(autouse=True)
    def _resource(self) -> Generator[None, None, None]:
        self.serverless_options = None
        yield

    def test_serverless_options(self) -> None:
        self.serverless_options = ServerlessOptions()

        assert not self.serverless_options.debug
        assert self.serverless_options.log_level == logging.WARN
        assert not self.serverless_options.extra_http_headers
        assert not self.serverless_options.allow_exit_as_root
        assert self.serverless_options.span_filters == {
            "exclude": INTERNAL_SPAN_FILTERS
        }
        assert self.serverless_options.secrets_matcher == "contains-ignore-case"
        assert self.serverless_options.secrets_list == ["key", "pass", "secret"]
        assert not self.serverless_options.secrets
        assert not self.serverless_options.agent_key
        assert not self.serverless_options.endpoint_url
        assert self.serverless_options.ssl_verify
        assert not self.serverless_options.endpoint_proxy
        assert self.serverless_options.timeout == 0.8

    @patch.dict(
        os.environ,
        {
            "INSTANA_AGENT_KEY": "key1",
            "INSTANA_ENDPOINT_URL": "localhost",
            "INSTANA_DISABLE_CA_CHECK": "true",
            "INSTANA_ENDPOINT_PROXY": "proxy1",
            "INSTANA_TIMEOUT": "3000",
            "INSTANA_LOG_LEVEL": "info",
        },
    )
    def test_serverless_options_with_env_vars(self) -> None:
        self.serverless_options = ServerlessOptions()

        assert self.serverless_options.agent_key == "key1"
        assert self.serverless_options.endpoint_url == "localhost"
        assert not self.serverless_options.ssl_verify
        assert self.serverless_options.endpoint_proxy == {"https": "proxy1"}
        assert self.serverless_options.timeout == 3
        assert self.serverless_options.log_level == logging.INFO


class TestAWSLambdaOptions:
    @pytest.fixture(autouse=True)
    def _resource(self) -> Generator[None, None, None]:
        self.aws_lambda_options = None
        yield

    def test_aws_lambda_options(self) -> None:
        self.aws_lambda_options = AWSLambdaOptions()

        assert not self.aws_lambda_options.agent_key
        assert not self.aws_lambda_options.endpoint_url
        assert self.aws_lambda_options.ssl_verify
        assert not self.aws_lambda_options.endpoint_proxy
        assert self.aws_lambda_options.timeout == 0.8
        assert self.aws_lambda_options.log_level == logging.WARN


class TestAWSFargateOptions:
    @pytest.fixture(autouse=True)
    def _resource(self) -> Generator[None, None, None]:
        self.aws_fargate_options = None
        yield

    def test_aws_fargate_options(self) -> None:
        self.aws_fargate_options = AWSFargateOptions()

        assert not self.aws_fargate_options.agent_key
        assert not self.aws_fargate_options.endpoint_url
        assert self.aws_fargate_options.ssl_verify
        assert not self.aws_fargate_options.endpoint_proxy
        assert self.aws_fargate_options.timeout == 0.8
        assert self.aws_fargate_options.log_level == logging.WARN
        assert not self.aws_fargate_options.tags
        assert not self.aws_fargate_options.zone

    @patch.dict(
        os.environ,
        {
            "INSTANA_AGENT_KEY": "key1",
            "INSTANA_ENDPOINT_URL": "localhost",
            "INSTANA_DISABLE_CA_CHECK": "true",
            "INSTANA_ENDPOINT_PROXY": "proxy1",
            "INSTANA_TIMEOUT": "3000",
            "INSTANA_LOG_LEVEL": "info",
            "INSTANA_TAGS": "key1=value1,key2=value2",
            "INSTANA_ZONE": "zone1",
        },
    )
    def test_aws_fargate_options_with_env_vars(self) -> None:
        self.aws_fargate_options = AWSFargateOptions()

        assert self.aws_fargate_options.agent_key == "key1"
        assert self.aws_fargate_options.endpoint_url == "localhost"
        assert not self.aws_fargate_options.ssl_verify
        assert self.aws_fargate_options.endpoint_proxy == {"https": "proxy1"}
        assert self.aws_fargate_options.timeout == 3
        assert self.aws_fargate_options.log_level == logging.INFO

        assert self.aws_fargate_options.tags == {"key1": "value1", "key2": "value2"}
        assert self.aws_fargate_options.zone == "zone1"


class TestEKSFargateOptions:
    @pytest.fixture(autouse=True)
    def _resource(self) -> Generator[None, None, None]:
        self.eks_fargate_options = None
        yield

    def test_eks_fargate_options(self) -> None:
        self.eks_fargate_options = EKSFargateOptions()

        assert not self.eks_fargate_options.agent_key
        assert not self.eks_fargate_options.endpoint_url
        assert self.eks_fargate_options.ssl_verify
        assert not self.eks_fargate_options.endpoint_proxy
        assert self.eks_fargate_options.timeout == 0.8
        assert self.eks_fargate_options.log_level == logging.WARN

    @patch.dict(
        os.environ,
        {
            "INSTANA_AGENT_KEY": "key1",
            "INSTANA_ENDPOINT_URL": "localhost",
            "INSTANA_DISABLE_CA_CHECK": "true",
            "INSTANA_ENDPOINT_PROXY": "proxy1",
            "INSTANA_TIMEOUT": "3000",
            "INSTANA_LOG_LEVEL": "info",
        },
    )
    def test_eks_fargate_options_with_env_vars(self) -> None:
        self.eks_fargate_options = EKSFargateOptions()

        assert self.eks_fargate_options.agent_key == "key1"
        assert self.eks_fargate_options.endpoint_url == "localhost"
        assert not self.eks_fargate_options.ssl_verify
        assert self.eks_fargate_options.endpoint_proxy == {"https": "proxy1"}
        assert self.eks_fargate_options.timeout == 3
        assert self.eks_fargate_options.log_level == logging.INFO


class TestGCROptions:
    @pytest.fixture(autouse=True)
    def _resource(self) -> Generator[None, None, None]:
        self.gcr_options = None
        yield

    def test_gcr_options(self) -> None:
        self.gcr_options = GCROptions()

        assert not self.gcr_options.debug
        assert self.gcr_options.log_level == logging.WARN
        assert not self.gcr_options.extra_http_headers
        assert not self.gcr_options.allow_exit_as_root
        assert self.gcr_options.span_filters == {"exclude": INTERNAL_SPAN_FILTERS}
        assert self.gcr_options.secrets_matcher == "contains-ignore-case"
        assert self.gcr_options.secrets_list == ["key", "pass", "secret"]
        assert not self.gcr_options.secrets
        assert not self.gcr_options.agent_key
        assert not self.gcr_options.endpoint_url
        assert self.gcr_options.ssl_verify
        assert not self.gcr_options.endpoint_proxy
        assert self.gcr_options.timeout == 0.8

    @patch.dict(
        os.environ,
        {
            "INSTANA_AGENT_KEY": "key1",
            "INSTANA_ENDPOINT_URL": "localhost",
            "INSTANA_DISABLE_CA_CHECK": "true",
            "INSTANA_ENDPOINT_PROXY": "proxy1",
            "INSTANA_TIMEOUT": "3000",
            "INSTANA_LOG_LEVEL": "info",
        },
    )
    def test_gcr_options_with_env_vars(self) -> None:
        self.gcr_options = GCROptions()

        assert self.gcr_options.agent_key == "key1"
        assert self.gcr_options.endpoint_url == "localhost"
        assert not self.gcr_options.ssl_verify
        assert self.gcr_options.endpoint_proxy == {"https": "proxy1"}
        assert self.gcr_options.timeout == 3
        assert self.gcr_options.log_level == logging.INFO


class TestStackTraceConfiguration:
    """Test stack trace configuration options."""

    @pytest.fixture(autouse=True)
    def _resource(self) -> Generator[None, None, None]:
        self.options = None
        yield
        if "tracing" in config:
            del config["tracing"]

    def test_stack_trace_defaults(self) -> None:
        """Test default stack trace configuration."""
        self.options = BaseOptions()

        assert self.options.stack_trace_level == "all"
        assert self.options.stack_trace_length == 30
        assert self.options.stack_trace_technology_config == {}

    @pytest.mark.parametrize(
        "level_value,expected_level",
        [
            ("error", "error"),
            ("none", "none"),
            ("all", "all"),
            ("ERROR", "error"),  # Case insensitive
        ],
    )
    def test_stack_trace_level_env_var(
        self,
        level_value: str,
        expected_level: str,
    ) -> None:
        """Test INSTANA_STACK_TRACE environment variable with valid values."""
        with patch.dict(os.environ, {"INSTANA_STACK_TRACE": level_value}):
            self.options = BaseOptions()
            assert self.options.stack_trace_level == expected_level
            assert self.options.stack_trace_length == 30  # Default

    def test_stack_trace_level_env_var_invalid(
        self,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Test INSTANA_STACK_TRACE with invalid value falls back to default."""
        caplog.set_level(logging.WARNING, logger="instana")
        with patch.dict(os.environ, {"INSTANA_STACK_TRACE": "INVALID"}):
            self.options = BaseOptions()
            assert self.options.stack_trace_level == "all"  # Falls back to default
            assert any(
                "Invalid stack-trace value from INSTANA_STACK_TRACE" in message
                for message in caplog.messages
            )

    @pytest.mark.parametrize(
        "length_value,expected_length",
        [
            ("25", 25),
            ("60", 60),  # Not capped here, capped when add_stack() is called
        ],
    )
    def test_stack_trace_length_env_var(
        self,
        length_value: str,
        expected_length: int,
    ) -> None:
        """Test INSTANA_STACK_TRACE_LENGTH environment variable with valid values."""
        with patch.dict(os.environ, {"INSTANA_STACK_TRACE_LENGTH": length_value}):
            self.options = BaseOptions()
            assert self.options.stack_trace_level == "all"  # Default
            assert self.options.stack_trace_length == expected_length

    @pytest.mark.parametrize(
        "length_value,expected_warning",
        [
            ("0", "must be positive"),
            ("-5", "must be positive"),
            ("invalid", "Invalid stack-trace-length from INSTANA_STACK_TRACE_LENGTH"),
        ],
    )
    def test_stack_trace_length_env_var_invalid(
        self,
        caplog: pytest.LogCaptureFixture,
        length_value: str,
        expected_warning: str,
    ) -> None:
        """Test INSTANA_STACK_TRACE_LENGTH with invalid values."""
        caplog.set_level(logging.WARNING, logger="instana")
        with patch.dict(os.environ, {"INSTANA_STACK_TRACE_LENGTH": length_value}):
            self.options = BaseOptions()
            assert self.options.stack_trace_length == 30  # Falls back to default
            assert any(expected_warning in message for message in caplog.messages)

    def test_stack_trace_both_env_vars(self) -> None:
        """Test both INSTANA_STACK_TRACE and INSTANA_STACK_TRACE_LENGTH."""
        with patch.dict(
            os.environ,
            {
                "INSTANA_STACK_TRACE": "error",
                "INSTANA_STACK_TRACE_LENGTH": "15",
            },
        ):
            self.options = BaseOptions()
            assert self.options.stack_trace_level == "error"
            assert self.options.stack_trace_length == 15

    def test_stack_trace_in_code_config(self) -> None:
        """Test in-code configuration for stack trace."""
        config["tracing"] = {
            "global": {"stack_trace": "error", "stack_trace_length": 20}
        }
        self.options = BaseOptions()
        assert self.options.stack_trace_level == "error"
        assert self.options.stack_trace_length == 20

    def test_stack_trace_agent_config(self) -> None:
        """Test agent configuration for stack trace."""
        self.options = StandardOptions()

        test_tracing = {"global": {"stack-trace": "error", "stack-trace-length": 15}}
        self.options.set_tracing(test_tracing)

        assert self.options.stack_trace_level == "error"
        assert self.options.stack_trace_length == 15

    def test_stack_trace_precedence_env_over_in_code(self) -> None:
        """Test environment variables take precedence over in-code config."""
        config["tracing"] = {"global": {"stack_trace": "all", "stack_trace_length": 10}}

        with patch.dict(
            os.environ,
            {
                "INSTANA_STACK_TRACE": "error",
                "INSTANA_STACK_TRACE_LENGTH": "25",
            },
        ):
            self.options = BaseOptions()
            assert self.options.stack_trace_level == "error"
            assert self.options.stack_trace_length == 25

    def test_stack_trace_precedence_in_code_over_agent(self) -> None:
        """Test in-code config takes precedence over agent config."""
        config["tracing"] = {
            "global": {"stack_trace": "error", "stack_trace_length": 20}
        }

        self.options = StandardOptions()

        test_tracing = {"global": {"stack-trace": "all", "stack-trace-length": 10}}
        self.options.set_tracing(test_tracing)

        # In-code config should win
        assert self.options.stack_trace_level == "error"
        assert self.options.stack_trace_length == 20

    def test_stack_trace_technology_specific_override(self) -> None:
        """Test technology-specific stack trace configuration."""
        self.options = StandardOptions()

        test_tracing = {
            "global": {"stack-trace": "error", "stack-trace-length": 25},
            "kafka": {"stack-trace": "all", "stack-trace-length": 35},
            "redis": {"stack-trace": "none"},
        }
        self.options.set_tracing(test_tracing)

        # Global config
        assert self.options.stack_trace_level == "error"
        assert self.options.stack_trace_length == 25

        # Kafka-specific override
        level, length = self.options.get_stack_trace_config("kafka-producer")
        assert level == "all"
        assert length == 35

        # Redis-specific override (inherits length from global)
        level, length = self.options.get_stack_trace_config("redis")
        assert level == "none"
        assert length == 25

        # Non-overridden span uses global
        level, length = self.options.get_stack_trace_config("mysql")
        assert level == "error"
        assert length == 25

    def test_get_stack_trace_config_with_hyphenated_span_name(self) -> None:
        """Test get_stack_trace_config extracts technology name correctly."""
        self.options = StandardOptions()
        self.options.stack_trace_technology_config = {
            "kafka": {"level": "all", "length": 35}
        }

        # Should match "kafka" from "kafka-producer"
        level, length = self.options.get_stack_trace_config("kafka-producer")
        assert level == "all"
        assert length == 35

        # Should match "kafka" from "kafka-consumer"
        level, length = self.options.get_stack_trace_config("kafka-consumer")
        assert level == "all"
        assert length == 35

    def test_stack_trace_yaml_config_basic(self) -> None:
        """Test YAML configuration for stack trace (basic format)."""
        with patch.dict(
            os.environ,
            {"INSTANA_CONFIG_PATH": "tests/util/test_stack_trace_config_1.yaml"},
        ):
            self.options = BaseOptions()
            assert self.options.stack_trace_level == "all"
            assert self.options.stack_trace_length == 15

    def test_stack_trace_yaml_config_with_prefix(
        self,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Test YAML configuration with com.instana prefix."""
        caplog.set_level(logging.WARNING, logger="instana")
        with patch.dict(
            os.environ,
            {"INSTANA_CONFIG_PATH": "tests/util/test_stack_trace_config_2.yaml"},
        ):
            self.options = BaseOptions()
            assert self.options.stack_trace_level == "error"
            assert self.options.stack_trace_length == 20

            assert (
                'Please use "tracing" instead of "com.instana.tracing" for local configuration file.'
                in caplog.messages
            )

    def test_stack_trace_yaml_config_disabled(self) -> None:
        """Test YAML configuration with stack trace disabled."""
        with patch.dict(
            os.environ,
            {"INSTANA_CONFIG_PATH": "tests/util/test_stack_trace_config_3.yaml"},
        ):
            self.options = BaseOptions()
            assert self.options.stack_trace_level == "none"
            assert self.options.stack_trace_length == 5

    def test_stack_trace_yaml_config_invalid(
        self,
        caplog: pytest.LogCaptureFixture,
    ) -> None:
        """Test YAML configuration with invalid values."""
        caplog.set_level(logging.WARNING, logger="instana")
        with patch.dict(
            os.environ,
            {"INSTANA_CONFIG_PATH": "tests/util/test_stack_trace_config_4.yaml"},
        ):
            self.options = BaseOptions()
            # Should fall back to defaults
            assert self.options.stack_trace_level == "all"
            assert self.options.stack_trace_length == 30
            assert any(
                "Invalid stack-trace value" in message for message in caplog.messages
            )
            assert any("must be positive" in message for message in caplog.messages)

    def test_stack_trace_yaml_config_partial(self) -> None:
        """Test YAML configuration with only stack-trace (no length)."""
        with patch.dict(
            os.environ,
            {"INSTANA_CONFIG_PATH": "tests/util/test_stack_trace_config_5.yaml"},
        ):
            self.options = BaseOptions()
            assert self.options.stack_trace_level == "error"
            assert self.options.stack_trace_length == 30  # Default

    def test_stack_trace_precedence_env_over_yaml(self) -> None:
        """Test environment variables take precedence over YAML config."""
        with patch.dict(
            os.environ,
            {
                "INSTANA_CONFIG_PATH": "tests/util/test_stack_trace_config_1.yaml",
                "INSTANA_STACK_TRACE": "error",
                "INSTANA_STACK_TRACE_LENGTH": "25",
            },
        ):
            self.options = BaseOptions()
            # Env vars should override YAML
            assert self.options.stack_trace_level == "error"
            assert self.options.stack_trace_length == 25

    def test_stack_trace_precedence_yaml_over_in_code(self) -> None:
        """Test YAML config takes precedence over in-code config."""
        config["tracing"] = {
            "global": {"stack_trace": "error", "stack_trace_length": 10}
        }

        with patch.dict(
            os.environ,
            {"INSTANA_CONFIG_PATH": "tests/util/test_stack_trace_config_1.yaml"},
        ):
            self.options = BaseOptions()
            # YAML should override in-code config
            assert self.options.stack_trace_level == "all"
            assert self.options.stack_trace_length == 15

    def test_stack_trace_precedence_yaml_over_agent(self) -> None:
        """Test YAML config takes precedence over agent config."""
        with patch.dict(
            os.environ,
            {"INSTANA_CONFIG_PATH": "tests/util/test_stack_trace_config_2.yaml"},
        ):
            self.options = StandardOptions()

            test_tracing = {"global": {"stack-trace": "all", "stack-trace-length": 30}}
            self.options.set_tracing(test_tracing)

            # YAML should override agent config
            assert self.options.stack_trace_level == "error"
            assert self.options.stack_trace_length == 20


class TestHttpExitClassification:
    """Tests for HTTP exit 4xx error classification configuration."""

    @pytest.fixture(autouse=True)
    def _cleanup(self) -> Generator[None, None, None]:
        yield
        for key in (
            "INSTANA_TRACING_HTTP_EXIT_CLASSIFY_ALL_4XX_AS_ERRORS",
            "INSTANA_TRACING_HTTP_EXIT_CLASSIFY_AS_ERRORS",
        ):
            os.environ.pop(key, None)

    # ------------------------------------------------------------------ defaults
    def test_defaults_are_off(self) -> None:
        opts = BaseOptions()
        assert opts.http_exit_classify_all_4xx_as_errors is False
        assert opts.http_exit_classify_as_errors == []

    # ------------------------------------------------------------------ env var: classify_all
    def test_env_classify_all_true(self) -> None:
        os.environ["INSTANA_TRACING_HTTP_EXIT_CLASSIFY_ALL_4XX_AS_ERRORS"] = "true"
        opts = BaseOptions()
        assert opts.http_exit_classify_all_4xx_as_errors is True
        assert opts.http_exit_classify_as_errors == []

    def test_env_classify_all_false(self) -> None:
        os.environ["INSTANA_TRACING_HTTP_EXIT_CLASSIFY_ALL_4XX_AS_ERRORS"] = "false"
        opts = BaseOptions()
        assert opts.http_exit_classify_all_4xx_as_errors is False

    # ------------------------------------------------------------------ env var: classify_codes
    def test_env_classify_codes_valid(self) -> None:
        os.environ["INSTANA_TRACING_HTTP_EXIT_CLASSIFY_AS_ERRORS"] = "401,403"
        opts = BaseOptions()
        assert opts.http_exit_classify_as_errors == [401, 403]
        assert opts.http_exit_classify_all_4xx_as_errors is False

    def test_env_classify_codes_with_spaces(self) -> None:
        os.environ["INSTANA_TRACING_HTTP_EXIT_CLASSIFY_AS_ERRORS"] = " 401 , 403 "
        opts = BaseOptions()
        assert opts.http_exit_classify_as_errors == [401, 403]

    def test_env_classify_codes_out_of_range_ignored(self) -> None:
        os.environ["INSTANA_TRACING_HTTP_EXIT_CLASSIFY_AS_ERRORS"] = "401,500,200"
        opts = BaseOptions()
        # 500 and 200 are outside 400-499, only 401 should remain
        assert opts.http_exit_classify_as_errors == [401]

    def test_env_classify_codes_takes_precedence_over_classify_all(self) -> None:
        """When classify_as_errors env var is set, classify_all env var must be ignored."""
        os.environ["INSTANA_TRACING_HTTP_EXIT_CLASSIFY_AS_ERRORS"] = "401"
        os.environ["INSTANA_TRACING_HTTP_EXIT_CLASSIFY_ALL_4XX_AS_ERRORS"] = "true"
        opts = BaseOptions()
        assert opts.http_exit_classify_as_errors == [401]
        # classify_all must stay False because classify_codes took precedence
        assert opts.http_exit_classify_all_4xx_as_errors is False

    # ------------------------------------------------------------------ agent config via set_tracing
    def test_set_tracing_classify_all(self) -> None:
        opts = StandardOptions()
        opts.set_tracing({"http": {"exit": {"classify-all-4xx-as-errors": True}}})
        assert opts.http_exit_classify_all_4xx_as_errors is True

    def test_set_tracing_classify_codes(self) -> None:
        opts = StandardOptions()
        opts.set_tracing({"http": {"exit": {"classify-as-errors": [401, 403]}}})
        assert opts.http_exit_classify_as_errors == [401, 403]

    def test_set_tracing_classify_codes_out_of_range_ignored(self) -> None:
        opts = StandardOptions()
        opts.set_tracing({"http": {"exit": {"classify-as-errors": [401, 500, 200]}}})
        assert opts.http_exit_classify_as_errors == [401]

    def test_set_tracing_classify_codes_wins_over_classify_all(self) -> None:
        """classify-as-errors in agent config takes precedence over classify-all-4xx-as-errors."""
        opts = StandardOptions()
        opts.set_tracing({
            "http": {
                "exit": {
                    "classify-all-4xx-as-errors": True,
                    "classify-as-errors": [401],
                }
            }
        })
        assert opts.http_exit_classify_as_errors == [401]
        # classify_all must remain False (codes list took precedence inside _apply_agent_http_exit_classification)
        assert opts.http_exit_classify_all_4xx_as_errors is False

    def test_env_var_takes_precedence_over_agent_config(self) -> None:
        """Env var has higher priority than agent config."""
        os.environ["INSTANA_TRACING_HTTP_EXIT_CLASSIFY_ALL_4XX_AS_ERRORS"] = "true"
        opts = StandardOptions()
        # Agent config says False — env var should win
        opts.set_tracing({"http": {"exit": {"classify-all-4xx-as-errors": False}}})
        assert opts.http_exit_classify_all_4xx_as_errors is True

    # ------------------------------------------------------------------ env var: classify_all invalid value
    def test_env_classify_all_non_truthy_value_stays_false(self, monkeypatch) -> None:
        """A value not recognised as truthy by is_truthy() results in False (no warning needed)."""
        monkeypatch.setenv("INSTANA_TRACING_HTTP_EXIT_CLASSIFY_ALL_4XX_AS_ERRORS", "yes")
        opts = BaseOptions()
        assert opts.http_exit_classify_all_4xx_as_errors is False

    def test_env_classify_all_invalid_does_not_fall_through_to_yaml(
        self, monkeypatch, tmp_path
    ) -> None:
        """An invalid CLASSIFY_ALL value must still block YAML from being read (env var set → YAML skipped)."""
        yaml_file = tmp_path / "config.yaml"
        yaml_file.write_text(
            "tracing:\n  http:\n    exit:\n      classify-all-4xx-as-errors: true\n"
        )
        monkeypatch.setenv("INSTANA_CONFIG_PATH", str(yaml_file))
        monkeypatch.setenv("INSTANA_TRACING_HTTP_EXIT_CLASSIFY_ALL_4XX_AS_ERRORS", "garbage")
        opts = BaseOptions()
        # Invalid env var → warning + default; YAML must NOT override because the env var branch was entered
        assert opts.http_exit_classify_all_4xx_as_errors is False

    def test_env_classify_all_false_does_not_fall_through_to_yaml(
        self, monkeypatch, tmp_path
    ) -> None:
        """CLASSIFY_ALL=false must take precedence over YAML (explicit false wins, YAML skipped)."""
        yaml_file = tmp_path / "config.yaml"
        yaml_file.write_text(
            "tracing:\n  http:\n    exit:\n      classify-all-4xx-as-errors: true\n"
        )
        monkeypatch.setenv("INSTANA_CONFIG_PATH", str(yaml_file))
        monkeypatch.setenv("INSTANA_TRACING_HTTP_EXIT_CLASSIFY_ALL_4XX_AS_ERRORS", "false")
        opts = BaseOptions()
        # Env var says false explicitly → YAML must NOT override
        assert opts.http_exit_classify_all_4xx_as_errors is False


class TestDisableServerTiming:
    """Tests for tracing.global.disable-server-timing configuration."""

    @pytest.fixture(autouse=True)
    def _cleanup(self) -> Generator[None, None, None]:
        yield
        for key in ("INSTANA_TRACING_DISABLE_SERVER_TIMING", "INSTANA_CONFIG_PATH"):
            os.environ.pop(key, None)

    @staticmethod
    def _write_yaml(tmp_path, value: str, root: str = "tracing") -> str:
        path = tmp_path / "config.yaml"
        path.write_text(f"{root}:\n  global:\n    disable-server-timing: {value}\n")
        return str(path)

    def test_default_is_enabled(self) -> None:
        assert BaseOptions().disable_server_timing is False
        assert StandardOptions().disable_server_timing is False

    @pytest.mark.parametrize("value", ["true", "True", "1"])
    def test_env_var_truthy(self, value: str) -> None:
        os.environ["INSTANA_TRACING_DISABLE_SERVER_TIMING"] = value
        assert BaseOptions().disable_server_timing is True

    @pytest.mark.parametrize("value", ["false", "0", "", "nope"])
    def test_env_var_not_truthy(self, value: str) -> None:
        os.environ["INSTANA_TRACING_DISABLE_SERVER_TIMING"] = value
        assert BaseOptions().disable_server_timing is False

    @pytest.mark.parametrize("root", ["tracing", "com.instana.tracing"])
    def test_yaml(self, tmp_path, root: str) -> None:
        os.environ["INSTANA_CONFIG_PATH"] = self._write_yaml(tmp_path, "true", root)
        assert BaseOptions().disable_server_timing is True

    def test_yaml_false(self, tmp_path) -> None:
        os.environ["INSTANA_CONFIG_PATH"] = self._write_yaml(tmp_path, "false")
        assert BaseOptions().disable_server_timing is False

    def test_env_var_wins_over_yaml(self, tmp_path) -> None:
        os.environ["INSTANA_CONFIG_PATH"] = self._write_yaml(tmp_path, "false")
        os.environ["INSTANA_TRACING_DISABLE_SERVER_TIMING"] = "true"
        assert BaseOptions().disable_server_timing is True

    def test_agent_config(self) -> None:
        opts = StandardOptions()
        opts.set_from({"tracing": {"global": {"disable-server-timing": True}}})
        assert opts.disable_server_timing is True

    def test_agent_config_runtime_change(self) -> None:
        opts = StandardOptions()
        opts.set_from({"tracing": {"global": {"disable-server-timing": True}}})
        opts.set_from({"tracing": {"global": {"disable-server-timing": False}}})
        assert opts.disable_server_timing is False

    def test_agent_config_unrelated_global_keys_do_not_change_it(self) -> None:
        opts = StandardOptions()
        opts.set_from({"tracing": {"global": {"stack-trace": "error"}}})
        assert opts.disable_server_timing is False

    def test_env_var_wins_over_agent_config(self) -> None:
        os.environ["INSTANA_TRACING_DISABLE_SERVER_TIMING"] = "true"
        opts = StandardOptions()
        opts.set_from({"tracing": {"global": {"disable-server-timing": False}}})
        assert opts.disable_server_timing is True

    def test_yaml_wins_over_agent_config(self, tmp_path) -> None:
        os.environ["INSTANA_CONFIG_PATH"] = self._write_yaml(tmp_path, "true")
        opts = StandardOptions()
        opts.set_from({"tracing": {"global": {"disable-server-timing": False}}})
        assert opts.disable_server_timing is True


class TestDisableW3cSampledFlagInheritance:
    """Tests for tracing.global.disable-w3c-sampled-flag-inheritance configuration."""

    ENV_VAR = "INSTANA_TRACING_DISABLE_W3C_SAMPLED_FLAG_INHERITANCE"

    @pytest.fixture(autouse=True)
    def _cleanup(self) -> Generator[None, None, None]:
        yield
        for key in (self.ENV_VAR, "INSTANA_CONFIG_PATH"):
            os.environ.pop(key, None)

    @staticmethod
    def _write_yaml(tmp_path, value: str, root: str = "tracing") -> str:
        path = tmp_path / "config.yaml"
        path.write_text(
            f"{root}:\n  global:\n    disable-w3c-sampled-flag-inheritance: {value}\n"
        )
        return str(path)

    def test_default_is_inheriting(self) -> None:
        assert BaseOptions().disable_w3c_sampled_flag_inheritance is False
        assert StandardOptions().disable_w3c_sampled_flag_inheritance is False

    @pytest.mark.parametrize("value", ["true", "True", "1"])
    def test_env_var_truthy(self, value: str) -> None:
        os.environ[self.ENV_VAR] = value
        assert BaseOptions().disable_w3c_sampled_flag_inheritance is True

    @pytest.mark.parametrize("value", ["false", "0", "", "nope"])
    def test_env_var_not_truthy(self, value: str) -> None:
        os.environ[self.ENV_VAR] = value
        assert BaseOptions().disable_w3c_sampled_flag_inheritance is False

    @pytest.mark.parametrize("root", ["tracing", "com.instana.tracing"])
    def test_yaml(self, tmp_path, root: str) -> None:
        os.environ["INSTANA_CONFIG_PATH"] = self._write_yaml(tmp_path, "true", root)
        assert BaseOptions().disable_w3c_sampled_flag_inheritance is True

    def test_yaml_false(self, tmp_path) -> None:
        os.environ["INSTANA_CONFIG_PATH"] = self._write_yaml(tmp_path, "false")
        assert BaseOptions().disable_w3c_sampled_flag_inheritance is False

    def test_env_var_wins_over_yaml(self, tmp_path) -> None:
        os.environ["INSTANA_CONFIG_PATH"] = self._write_yaml(tmp_path, "false")
        os.environ[self.ENV_VAR] = "true"
        assert BaseOptions().disable_w3c_sampled_flag_inheritance is True

    def test_agent_config(self) -> None:
        opts = StandardOptions()
        opts.set_from(
            {"tracing": {"global": {"disable-w3c-sampled-flag-inheritance": True}}}
        )
        assert opts.disable_w3c_sampled_flag_inheritance is True

    def test_agent_config_runtime_change(self) -> None:
        opts = StandardOptions()
        opts.set_from(
            {"tracing": {"global": {"disable-w3c-sampled-flag-inheritance": True}}}
        )
        opts.set_from(
            {"tracing": {"global": {"disable-w3c-sampled-flag-inheritance": False}}}
        )
        assert opts.disable_w3c_sampled_flag_inheritance is False

    def test_agent_config_unrelated_global_keys_do_not_change_it(self) -> None:
        opts = StandardOptions()
        opts.set_from({"tracing": {"global": {"stack-trace": "error"}}})
        assert opts.disable_w3c_sampled_flag_inheritance is False

    def test_env_var_wins_over_agent_config(self) -> None:
        os.environ[self.ENV_VAR] = "true"
        opts = StandardOptions()
        opts.set_from(
            {"tracing": {"global": {"disable-w3c-sampled-flag-inheritance": False}}}
        )
        assert opts.disable_w3c_sampled_flag_inheritance is True

    def test_yaml_wins_over_agent_config(self, tmp_path) -> None:
        os.environ["INSTANA_CONFIG_PATH"] = self._write_yaml(tmp_path, "true")
        opts = StandardOptions()
        opts.set_from(
            {"tracing": {"global": {"disable-w3c-sampled-flag-inheritance": False}}}
        )
        assert opts.disable_w3c_sampled_flag_inheritance is True
