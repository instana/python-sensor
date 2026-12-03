# (c) Copyright IBM Corp. 2021
# (c) Copyright Instana Inc. 2020


from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from instana.singletons import agent, get_tracer
from instana.util.ids import hex_id
from tests.apps.fastapi_app.app import fastapi_server
from tests.helpers import get_first_span_by_filter, get_spans_by_filter


def assert_fastapi_otel_spans(
    spans: list,
    http_route: str,
    *,
    expect_serialization: bool = True,
    http_status_code: int = 200,
) -> None:
    """Assert the OTel spans emitted by FastAPI >= 0.115.0.

    FastAPI registers itself against the global OTel TracerProvider (which
    Instana provides), so every request produces extra sdk spans that land in
    Instana's recorder.

    Per request FastAPI emits:
      - fastapi.dependencies  (always)
      - fastapi.endpoint      (always)
      - fastapi.serialization (only on non-exception responses)
      - GET /path             (always, but orphan: p == 0)

    Args:
        spans: full list returned by recorder.queued_spans()
        http_route: the OTel http.route value, e.g. "/" or "/users/{user_id}"
        expect_serialization: False for exception responses (4xx/5xx via HTTPException
            or Response() objects that bypass JSON serialization)
        http_status_code: expected http.response.status_code on the HTTP entry span
    """
    otel_sdk_spans = get_spans_by_filter(
        spans,
        lambda s: s.n == "sdk" and s.data["sdk"]["name"].startswith("fastapi."),
    )
    otel_names = {s.data["sdk"]["name"] for s in otel_sdk_spans}
    assert "fastapi.dependencies" in otel_names
    assert "fastapi.endpoint" in otel_names
    if expect_serialization:
        assert "fastapi.serialization" in otel_names
    else:
        assert "fastapi.serialization" not in otel_names

    http_entry_span = get_first_span_by_filter(
        spans,
        lambda s: s.n == "sdk" and s.data["sdk"]["name"] == f"GET {http_route}",
    )
    assert http_entry_span, f"FastAPI HTTP entry span 'GET {http_route}' not found"
    assert http_entry_span.p == 0, "FastAPI HTTP entry span must be orphan (p == 0)"
    tags = http_entry_span.data["sdk"]["custom"]["tags"]
    assert tags["http.request.method"] == "GET"
    assert tags["http.route"] == http_route
    assert tags["http.response.status_code"] == http_status_code


class TestFastAPI:
    @pytest.fixture(autouse=True)
    def _resource(self) -> Generator[None, None, None]:
        """SetUp and TearDown"""
        # setup
        # We are using the TestClient from Starlette/FastAPI to make it easier.
        self.client = TestClient(fastapi_server)

        # Clear all spans before a test run
        self.tracer = get_tracer()
        self.recorder = self.tracer.span_processor
        self.recorder.clear_spans()

        # Hack together a manual custom headers list; We'll use this in tests
        agent.options.extra_http_headers = [
            "X-Capture-This",
            "X-Capture-That",
            "X-Capture-This-Too",
            "X-Capture-That-Too",
        ]

    def test_vanilla_get(self) -> None:
        result = self.client.get("/")

        assert result
        assert result.status_code == 200
        assert "X-INSTANA-T" in result.headers
        assert "X-INSTANA-S" in result.headers
        assert "X-INSTANA-L" in result.headers
        assert "Server-Timing" in result.headers
        assert result.headers["X-INSTANA-L"] == "1"

        # FastAPI instrumentation (like all instrumentation) _always_ traces
        # unless told otherwise
        spans = self.recorder.queued_spans()

        # FastAPI >= 0.115.0 emits 4 extra OTel spans per request via the global
        # OTel provider that Instana registers: fastapi.dependencies,
        # fastapi.endpoint, fastapi.serialization, GET /
        assert len(spans) == 5
        span_filter = lambda span: span.n == "asgi"  # noqa: E731
        asgi_span = get_first_span_by_filter(spans, span_filter)
        assert asgi_span

        assert_fastapi_otel_spans(spans, "/")

    def test_basic_get(self) -> None:
        result = None
        with self.tracer.start_as_current_span("test") as span:
            # As TestClient() is based on httpx, and we don't support it yet,
            # we must pass the SDK trace_id and span_id to the ASGI server.
            span_context = span.get_span_context()
            headers = {
                "X-INSTANA-T": hex_id(span_context.trace_id),
                "X-INSTANA-S": hex_id(span_context.span_id),
            }
            result = self.client.get("/", headers=headers)

        assert result
        assert result.status_code == 200
        assert "X-INSTANA-T" in result.headers
        assert "X-INSTANA-S" in result.headers
        assert "X-INSTANA-L" in result.headers
        assert "Server-Timing" in result.headers
        assert result.headers["X-INSTANA-L"] == "1"

        spans = self.recorder.queued_spans()
        # FastAPI >= 0.115.0 adds 4 extra OTel spans per request:
        # fastapi.dependencies, fastapi.endpoint, fastapi.serialization, GET /
        # TODO: after support httpx, the expected value will be 7.
        assert len(spans) == 6

        span_filter = (  # noqa: E731
            lambda span: span.n == "sdk" and span.data["sdk"]["name"] == "test"
        )
        test_span = get_first_span_by_filter(spans, span_filter)
        assert test_span

        span_filter = lambda span: span.n == "asgi"  # noqa: E731
        asgi_span = get_first_span_by_filter(spans, span_filter)
        assert asgi_span

        assert test_span.t == asgi_span.t
        assert test_span.s == asgi_span.p

        assert result.headers["X-INSTANA-T"] == hex_id(asgi_span.t)
        assert result.headers["X-INSTANA-S"] == hex_id(asgi_span.s)
        assert result.headers["Server-Timing"] == f"intid;desc={hex_id(asgi_span.t)}"

        assert not asgi_span.ec
        assert asgi_span.data["http"]["host"] == "testserver"
        assert asgi_span.data["http"]["path"] == "/"
        assert asgi_span.data["http"]["path_tpl"] == "/"
        assert asgi_span.data["http"]["method"] == "GET"
        assert asgi_span.data["http"]["status"] == 200

        assert not asgi_span.data["http"]["error"]
        assert not asgi_span.data["http"]["params"]

        assert_fastapi_otel_spans(spans, "/")

    def test_400(self) -> None:
        result = None
        with self.tracer.start_as_current_span("test") as span:
            # As TestClient() is based on httpx, and we don't support it yet,
            # we must pass the SDK trace_id and span_id to the ASGI server.
            span_context = span.get_span_context()
            headers = {
                "X-INSTANA-T": hex_id(span_context.trace_id),
                "X-INSTANA-S": hex_id(span_context.span_id),
            }
            result = self.client.get("/400", headers=headers)

        assert result
        assert result.status_code == 400
        assert "X-INSTANA-T" in result.headers
        assert "X-INSTANA-S" in result.headers
        assert "X-INSTANA-L" in result.headers
        assert "Server-Timing" in result.headers
        assert result.headers["X-INSTANA-L"] == "1"

        spans = self.recorder.queued_spans()
        # FastAPI >= 0.115.0 adds 3 extra OTel spans per request:
        # fastapi.dependencies, fastapi.endpoint, GET /400 (orphan).
        # fastapi.serialization is absent on exception responses.
        # TODO: after support httpx, the expected value will be 6.
        assert len(spans) == 5

        span_filter = (  # noqa: E731
            lambda span: span.n == "sdk" and span.data["sdk"]["name"] == "test"
        )
        test_span = get_first_span_by_filter(spans, span_filter)
        assert test_span

        span_filter = lambda span: span.n == "asgi"  # noqa: E731
        asgi_span = get_first_span_by_filter(spans, span_filter)
        assert asgi_span

        assert test_span.t == asgi_span.t
        assert test_span.s == asgi_span.p

        assert result.headers["X-INSTANA-T"] == hex_id(asgi_span.t)
        assert result.headers["X-INSTANA-S"] == hex_id(asgi_span.s)
        assert result.headers["Server-Timing"] == f"intid;desc={hex_id(asgi_span.t)}"

        assert not asgi_span.ec
        assert asgi_span.data["http"]["host"] == "testserver"
        assert asgi_span.data["http"]["path"] == "/400"
        assert asgi_span.data["http"]["path_tpl"] == "/400"
        assert asgi_span.data["http"]["method"] == "GET"
        assert asgi_span.data["http"]["status"] == 400

        assert not asgi_span.data["http"]["error"]
        assert not asgi_span.data["http"]["params"]

        assert_fastapi_otel_spans(
            spans, "/400", expect_serialization=False, http_status_code=400
        )

    def test_500(self) -> None:
        result = None
        with self.tracer.start_as_current_span("test") as span:
            # As TestClient() is based on httpx, and we don't support it yet,
            # we must pass the SDK trace_id and span_id to the ASGI server.
            span_context = span.get_span_context()
            headers = {
                "X-INSTANA-T": hex_id(span_context.trace_id),
                "X-INSTANA-S": hex_id(span_context.span_id),
            }
            result = self.client.get("/500", headers=headers)

        assert result
        assert result.status_code == 500
        assert "X-INSTANA-T" in result.headers
        assert "X-INSTANA-S" in result.headers
        assert "X-INSTANA-L" in result.headers
        assert "Server-Timing" in result.headers
        assert result.headers["X-INSTANA-L"] == "1"

        spans = self.recorder.queued_spans()
        # FastAPI >= 0.115.0 adds 3 extra OTel spans per request:
        # fastapi.dependencies, fastapi.endpoint, GET /500 (orphan).
        # fastapi.serialization is absent on exception responses.
        # TODO: after support httpx, the expected value will be 6.
        assert len(spans) == 5

        span_filter = (  # noqa: E731
            lambda span: span.n == "sdk" and span.data["sdk"]["name"] == "test"
        )
        test_span = get_first_span_by_filter(spans, span_filter)
        assert test_span

        span_filter = lambda span: span.n == "asgi"  # noqa: E731
        asgi_span = get_first_span_by_filter(spans, span_filter)
        assert asgi_span

        assert test_span.t == asgi_span.t
        assert test_span.s == asgi_span.p

        assert result.headers["X-INSTANA-T"] == hex_id(asgi_span.t)
        assert result.headers["X-INSTANA-S"] == hex_id(asgi_span.s)
        assert result.headers["Server-Timing"] == f"intid;desc={hex_id(asgi_span.t)}"

        assert asgi_span.ec == 1
        assert asgi_span.data["http"]["host"] == "testserver"
        assert asgi_span.data["http"]["path"] == "/500"
        assert asgi_span.data["http"]["path_tpl"] == "/500"
        assert asgi_span.data["http"]["method"] == "GET"
        assert asgi_span.data["http"]["status"] == 500
        assert asgi_span.data["http"]["error"] == "500 response"
        assert not asgi_span.data["http"]["params"]

        assert_fastapi_otel_spans(
            spans, "/500", expect_serialization=False, http_status_code=500
        )
        # error.type is set by FastAPI on 5xx responses
        http_entry_span = get_first_span_by_filter(
            spans,
            lambda s: s.n == "sdk" and s.data["sdk"]["name"] == "GET /500",
        )
        assert "error.type" in http_entry_span.data["sdk"]["custom"]["tags"]

    def test_path_templates(self) -> None:
        result = None
        with self.tracer.start_as_current_span("test") as span:
            # As TestClient() is based on httpx, and we don't support it yet,
            # we must pass the SDK trace_id and span_id to the ASGI server.
            span_context = span.get_span_context()
            headers = {
                "X-INSTANA-T": hex_id(span_context.trace_id),
                "X-INSTANA-S": hex_id(span_context.span_id),
            }
            result = self.client.get("/users/1", headers=headers)

        assert result
        assert result.status_code == 200
        assert "X-INSTANA-T" in result.headers
        assert "X-INSTANA-S" in result.headers
        assert "X-INSTANA-L" in result.headers
        assert "Server-Timing" in result.headers
        assert result.headers["X-INSTANA-L"] == "1"

        spans = self.recorder.queued_spans()
        # FastAPI >= 0.115.0 adds 4 extra OTel spans per request:
        # fastapi.dependencies, fastapi.endpoint, fastapi.serialization, GET /users/{user_id}
        # TODO: after support httpx, the expected value will be 7.
        assert len(spans) == 6

        span_filter = (  # noqa: E731
            lambda span: span.n == "sdk" and span.data["sdk"]["name"] == "test"
        )
        test_span = get_first_span_by_filter(spans, span_filter)
        assert test_span

        span_filter = lambda span: span.n == "asgi"  # noqa: E731
        asgi_span = get_first_span_by_filter(spans, span_filter)
        assert asgi_span

        assert test_span.t == asgi_span.t
        assert test_span.s == asgi_span.p

        assert result.headers["X-INSTANA-T"] == hex_id(asgi_span.t)
        assert result.headers["X-INSTANA-S"] == hex_id(asgi_span.s)
        assert result.headers["Server-Timing"] == f"intid;desc={hex_id(asgi_span.t)}"

        assert not asgi_span.ec
        assert asgi_span.data["http"]["host"] == "testserver"
        assert asgi_span.data["http"]["path"] == "/users/1"
        assert asgi_span.data["http"]["path_tpl"] == "/users/{user_id}"
        assert asgi_span.data["http"]["method"] == "GET"
        assert asgi_span.data["http"]["status"] == 200
        assert not asgi_span.data["http"]["error"]
        assert not asgi_span.data["http"]["params"]

        assert_fastapi_otel_spans(spans, "/users/{user_id}")
        # url.path carries the resolved path (with actual param value)
        http_entry_span = get_first_span_by_filter(
            spans,
            lambda s: s.n == "sdk" and s.data["sdk"]["name"] == "GET /users/{user_id}",
        )
        assert http_entry_span.data["sdk"]["custom"]["tags"]["url.path"] == "/users/1"

    @pytest.mark.parametrize(
        "path, path_tpl",
        [
            ("/included/users/1", "/included/users/{user_id}"),
            ("/included/nested/items/1", "/included/nested/items/{item_id}"),
        ],
    )
    def test_path_templates_with_included_routers(
        self, path: str, path_tpl: str
    ) -> None:
        result = self.client.get(path)

        assert result
        assert result.status_code == 200

        spans = self.recorder.queued_spans()

        # FastAPI >= 0.115.0 adds 4 extra OTel spans per request:
        # fastapi.dependencies, fastapi.endpoint, fastapi.serialization, GET <route>
        assert len(spans) == 5

        asgi_span = get_first_span_by_filter(spans, lambda span: span.n == "asgi")
        assert asgi_span

        assert not asgi_span.ec
        assert asgi_span.data["http"]["path"] == path
        assert asgi_span.data["http"]["path_tpl"] == path_tpl
        assert asgi_span.data["http"]["method"] == "GET"
        assert asgi_span.data["http"]["status"] == 200

        assert_fastapi_otel_spans(spans, path_tpl)

    def test_iter_routes_without_iter_route_contexts(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # FastAPI 0.137.0 and 0.137.1 have no iter_route_contexts(), but the nodes
        # created by include_router() can flatten themselves. Older versions and
        # Starlette keep their routes flat.
        import instana.instrumentation.asgi as asgi

        class IncludedRouterNode:
            def __init__(self, contexts: list) -> None:
                self._contexts = contexts

            def effective_route_contexts(self):
                return iter(self._contexts)

        flat_route, nested_route = object(), object()
        monkeypatch.setattr(asgi, "iter_route_contexts", None)

        routes = [flat_route, IncludedRouterNode([nested_route])]
        assert list(asgi._iter_routes(routes)) == [flat_route, nested_route]

    def test_path_template_of_first_full_match_wins(self) -> None:
        # Starlette serves the first route that fully matches, so a later route
        # that also matches must not overwrite the path template.
        from unittest.mock import MagicMock

        from starlette.routing import Match

        from instana.instrumentation.asgi import InstanaASGIMiddleware

        class StubRoute:
            def __init__(self, path: str) -> None:
                self.path = path

            def matches(self, scope):
                return Match.FULL, {}

        app = MagicMock()
        app.routes = [StubRoute("/items/{item_id}"), StubRoute("/items/{name}")]
        span = MagicMock()
        scope = {"path": "/items/1", "method": "GET", "app": app}

        InstanaASGIMiddleware(None)._collect_kvs(scope, span)

        path_tpl_calls = [
            call.args
            for call in span.set_attribute.call_args_list
            if call.args[0] == "http.path_tpl"
        ]
        assert path_tpl_calls == [("http.path_tpl", "/items/{item_id}")]

    def test_secret_scrubbing(self) -> None:
        result = None
        with self.tracer.start_as_current_span("test") as span:
            # As TestClient() is based on httpx, and we don't support it yet,
            # we must pass the SDK trace_id and span_id to the ASGI server.
            span_context = span.get_span_context()
            headers = {
                "X-INSTANA-T": hex_id(span_context.trace_id),
                "X-INSTANA-S": hex_id(span_context.span_id),
            }
            result = self.client.get("/?secret=shhh", headers=headers)

        assert result
        assert result.status_code == 200
        assert "X-INSTANA-T" in result.headers
        assert "X-INSTANA-S" in result.headers
        assert "X-INSTANA-L" in result.headers
        assert "Server-Timing" in result.headers
        assert result.headers["X-INSTANA-L"] == "1"

        spans = self.recorder.queued_spans()
        # FastAPI >= 0.115.0 adds 4 extra OTel spans per request:
        # fastapi.dependencies, fastapi.endpoint, fastapi.serialization, GET /
        # TODO: after support httpx, the expected value will be 7.
        assert len(spans) == 6

        span_filter = (  # noqa: E731
            lambda span: span.n == "sdk" and span.data["sdk"]["name"] == "test"
        )
        test_span = get_first_span_by_filter(spans, span_filter)
        assert test_span

        span_filter = lambda span: span.n == "asgi"  # noqa: E731
        asgi_span = get_first_span_by_filter(spans, span_filter)
        assert asgi_span

        assert test_span.t == asgi_span.t
        assert test_span.s == asgi_span.p

        assert result.headers["X-INSTANA-T"] == hex_id(asgi_span.t)
        assert result.headers["X-INSTANA-S"] == hex_id(asgi_span.s)
        assert result.headers["Server-Timing"] == f"intid;desc={hex_id(asgi_span.t)}"

        assert not asgi_span.ec
        assert asgi_span.data["http"]["host"] == "testserver"
        assert asgi_span.data["http"]["path"] == "/"
        assert asgi_span.data["http"]["path_tpl"] == "/"
        assert asgi_span.data["http"]["method"] == "GET"
        assert asgi_span.data["http"]["status"] == 200

        assert not asgi_span.data["http"]["error"]
        assert asgi_span.data["http"]["params"] == "secret=<redacted>"

        assert_fastapi_otel_spans(spans, "/")

    def test_synthetic_request(self) -> None:
        with self.tracer.start_as_current_span("test") as span:
            # As TestClient() is based on httpx, and we don't support it yet,
            # we must pass the SDK trace_id and span_id to the ASGI server.
            span_context = span.get_span_context()
            headers = {
                "X-INSTANA-T": hex_id(span_context.trace_id),
                "X-INSTANA-S": hex_id(span_context.span_id),
                "X-INSTANA-SYNTHETIC": "1",
            }
            result = self.client.get("/", headers=headers)

        assert result
        assert result.status_code == 200
        assert "X-INSTANA-T" in result.headers
        assert "X-INSTANA-S" in result.headers
        assert "X-INSTANA-L" in result.headers
        assert "Server-Timing" in result.headers
        assert result.headers["X-INSTANA-L"] == "1"

        spans = self.recorder.queued_spans()
        # FastAPI >= 0.115.0 adds 4 extra OTel spans per request:
        # fastapi.dependencies, fastapi.endpoint, fastapi.serialization, GET /
        # TODO: after support httpx, the expected value will be 7.
        assert len(spans) == 6

        span_filter = (  # noqa: E731
            lambda span: span.n == "sdk" and span.data["sdk"]["name"] == "test"
        )
        test_span = get_first_span_by_filter(spans, span_filter)
        assert test_span

        span_filter = lambda span: span.n == "asgi"  # noqa: E731
        asgi_span = get_first_span_by_filter(spans, span_filter)
        assert asgi_span

        assert test_span.t == asgi_span.t
        assert test_span.s == asgi_span.p

        assert result.headers["X-INSTANA-T"] == hex_id(asgi_span.t)
        assert result.headers["X-INSTANA-S"] == hex_id(asgi_span.s)
        assert result.headers["Server-Timing"] == f"intid;desc={hex_id(asgi_span.t)}"

        assert not asgi_span.ec
        assert asgi_span.data["http"]["host"] == "testserver"
        assert asgi_span.data["http"]["path"] == "/"
        assert asgi_span.data["http"]["path_tpl"] == "/"
        assert asgi_span.data["http"]["method"] == "GET"
        assert asgi_span.data["http"]["status"] == 200

        assert not asgi_span.data["http"]["error"]
        assert not asgi_span.data["http"]["params"]

        assert asgi_span.sy
        assert not test_span.sy

        assert_fastapi_otel_spans(spans, "/")

    def test_request_header_capture(self) -> None:
        with self.tracer.start_as_current_span("test") as span:
            # As TestClient() is based on httpx, and we don't support it yet,
            # we must pass the SDK trace_id and span_id to the ASGI server.
            span_context = span.get_span_context()
            headers = {
                "X-INSTANA-T": hex_id(span_context.trace_id),
                "X-INSTANA-S": hex_id(span_context.span_id),
                "X-Capture-This": "this",
                "X-Capture-That": "that",
            }
            result = self.client.get("/", headers=headers)

        assert result
        assert result.status_code == 200
        assert "X-INSTANA-T" in result.headers
        assert "X-INSTANA-S" in result.headers
        assert "X-INSTANA-L" in result.headers
        assert "Server-Timing" in result.headers
        assert result.headers["X-INSTANA-L"] == "1"

        spans = self.recorder.queued_spans()
        # FastAPI >= 0.115.0 adds 4 extra OTel spans per request:
        # fastapi.dependencies, fastapi.endpoint, fastapi.serialization, GET /
        # TODO: after support httpx, the expected value will be 7.
        assert len(spans) == 6

        span_filter = (  # noqa: E731
            lambda span: span.n == "sdk" and span.data["sdk"]["name"] == "test"
        )
        test_span = get_first_span_by_filter(spans, span_filter)
        assert test_span

        span_filter = lambda span: span.n == "asgi"  # noqa: E731
        asgi_span = get_first_span_by_filter(spans, span_filter)
        assert asgi_span

        assert test_span.t == asgi_span.t
        assert test_span.s == asgi_span.p

        assert result.headers["X-INSTANA-T"] == hex_id(asgi_span.t)
        assert result.headers["X-INSTANA-S"] == hex_id(asgi_span.s)
        assert result.headers["Server-Timing"] == f"intid;desc={hex_id(asgi_span.t)}"

        assert not asgi_span.ec
        assert asgi_span.data["http"]["host"] == "testserver"
        assert asgi_span.data["http"]["path"] == "/"
        assert asgi_span.data["http"]["path_tpl"] == "/"
        assert asgi_span.data["http"]["method"] == "GET"
        assert asgi_span.data["http"]["status"] == 200

        assert not asgi_span.data["http"]["error"]
        assert not asgi_span.data["http"]["params"]

        assert "X-Capture-This" in asgi_span.data["http"]["header"]
        assert asgi_span.data["http"]["header"]["X-Capture-This"] == "this"
        assert "X-Capture-That" in asgi_span.data["http"]["header"]
        assert asgi_span.data["http"]["header"]["X-Capture-That"] == "that"

        assert_fastapi_otel_spans(spans, "/")

    def test_response_header_capture(self) -> None:
        # The background FastAPI server is pre-configured with custom headers
        # to capture.

        with self.tracer.start_as_current_span("test") as span:
            # As TestClient() is based on httpx, and we don't support it yet,
            # we must pass the SDK trace_id and span_id to the ASGI server.
            span_context = span.get_span_context()
            headers = {
                "X-INSTANA-T": hex_id(span_context.trace_id),
                "X-INSTANA-S": hex_id(span_context.span_id),
            }
            result = self.client.get("/response_headers", headers=headers)

        assert result
        assert result.status_code == 200
        assert "X-INSTANA-T" in result.headers
        assert "X-INSTANA-S" in result.headers
        assert "X-INSTANA-L" in result.headers
        assert "Server-Timing" in result.headers
        assert result.headers["X-INSTANA-L"] == "1"

        spans = self.recorder.queued_spans()
        # FastAPI >= 0.115.0 adds 3 extra OTel spans per request:
        # fastapi.dependencies, fastapi.endpoint, GET /response_headers (orphan).
        # fastapi.serialization is absent — Response() objects bypass JSON serialization.
        # TODO: after support httpx, the expected value will be 6.
        assert len(spans) == 5

        span_filter = (  # noqa: E731
            lambda span: span.n == "sdk" and span.data["sdk"]["name"] == "test"
        )
        test_span = get_first_span_by_filter(spans, span_filter)
        assert test_span

        span_filter = lambda span: span.n == "asgi"  # noqa: E731
        asgi_span = get_first_span_by_filter(spans, span_filter)
        assert asgi_span

        assert test_span.t == asgi_span.t
        assert test_span.s == asgi_span.p

        assert result.headers["X-INSTANA-T"] == hex_id(asgi_span.t)
        assert result.headers["X-INSTANA-S"] == hex_id(asgi_span.s)
        assert result.headers["Server-Timing"] == f"intid;desc={hex_id(asgi_span.t)}"

        assert not asgi_span.ec
        assert asgi_span.data["http"]["host"] == "testserver"
        assert asgi_span.data["http"]["path"] == "/response_headers"
        assert asgi_span.data["http"]["path_tpl"] == "/response_headers"
        assert asgi_span.data["http"]["method"] == "GET"
        assert asgi_span.data["http"]["status"] == 200

        assert not asgi_span.data["http"]["error"]
        assert not asgi_span.data["http"]["params"]

        assert "X-Capture-This-Too" in asgi_span.data["http"]["header"]
        assert asgi_span.data["http"]["header"]["X-Capture-This-Too"] == "this too"
        assert "X-Capture-That-Too" in asgi_span.data["http"]["header"]
        assert asgi_span.data["http"]["header"]["X-Capture-That-Too"] == "that too"

        # Response() objects bypass FastAPI's JSON serialization pipeline
        assert_fastapi_otel_spans(
            spans, "/response_headers", expect_serialization=False
        )

    def test_non_async_simple(self) -> None:
        with self.tracer.start_as_current_span("test") as span:
            # As TestClient() is based on httpx, and we don't support it yet,
            # we must pass the SDK trace_id and span_id to the ASGI server.
            span_context = span.get_span_context()
            headers = {
                "X-INSTANA-T": hex_id(span_context.trace_id),
                "X-INSTANA-S": hex_id(span_context.span_id),
            }
            result = self.client.get("/non_async_simple", headers=headers)

        assert result
        assert result.status_code == 200
        assert "X-INSTANA-S" in result.headers
        assert "X-INSTANA-T" in result.headers
        assert "X-INSTANA-L" in result.headers
        assert "Server-Timing" in result.headers
        assert result.headers["X-INSTANA-L"] == "1"

        spans = self.recorder.queued_spans()
        # FastAPI >= 0.115.0 adds 4 extra OTel spans per request (8 total for 2 requests):
        # fastapi.dependencies, fastapi.endpoint, GET /..., and one internal span each.
        assert len(spans) == 11

        span_filter = (  # noqa: E731
            lambda span: span.n == "sdk" and span.data["sdk"]["name"] == "test"
        )
        test_span = get_first_span_by_filter(spans, span_filter)
        assert test_span

        span_filter = lambda span: span.n == "asgi" and span.p == test_span.s  # noqa: E731
        asgi_span1 = get_first_span_by_filter(spans, span_filter)
        assert asgi_span1

        # asgi_span2 is a child of the fastapi.endpoint span which is itself a
        # child of asgi_span1; find it by excluding the first asgi span.
        span_filter = lambda span: span.n == "asgi" and span.s != asgi_span1.s  # noqa: E731
        asgi_span2 = get_first_span_by_filter(spans, span_filter)
        assert asgi_span2

        # Same traceId
        traceId = test_span.t
        assert asgi_span1.t == traceId
        assert asgi_span2.t == traceId

        assert result.headers["X-INSTANA-T"] == hex_id(asgi_span1.t)
        assert result.headers["X-INSTANA-S"] == hex_id(asgi_span1.s)
        assert result.headers["Server-Timing"] == f"intid;desc={hex_id(asgi_span1.t)}"

        assert not asgi_span1.ec
        assert asgi_span1.data["http"]["host"] == "testserver"
        assert asgi_span1.data["http"]["path"] == "/non_async_simple"
        assert asgi_span1.data["http"]["path_tpl"] == "/non_async_simple"
        assert asgi_span1.data["http"]["method"] == "GET"
        assert asgi_span1.data["http"]["status"] == 200
        assert not asgi_span1.data["http"]["error"]
        assert not asgi_span1.data["http"]["params"]

        assert not asgi_span2.ec
        assert asgi_span2.data["http"]["host"], "testserver"
        assert asgi_span2.data["http"]["path"], "/users/1"
        assert asgi_span2.data["http"]["path_tpl"], "/users/{user_id}"
        assert asgi_span2.data["http"]["method"], "GET"
        assert asgi_span2.data["http"]["status"], 200
        assert not asgi_span2.data["http"]["error"]
        assert not asgi_span2.data["http"]["params"]

    def test_non_async_threadpool(self) -> None:
        with self.tracer.start_as_current_span("test") as span:
            # As TestClient() is based on httpx, and we don't support it yet,
            # we must pass the SDK trace_id and span_id to the ASGI server.
            span_context = span.get_span_context()
            headers = {
                "X-INSTANA-T": hex_id(span_context.trace_id),
                "X-INSTANA-S": hex_id(span_context.span_id),
            }
            result = self.client.get("/non_async_threadpool", headers=headers)

        assert result
        assert result.status_code == 200
        assert "X-INSTANA-T" in result.headers
        assert "X-INSTANA-S" in result.headers
        assert "X-INSTANA-L" in result.headers
        assert "Server-Timing" in result.headers
        assert result.headers["X-INSTANA-L"] == "1"

        spans = self.recorder.queued_spans()
        # FastAPI >= 0.115.0 adds 4 extra OTel spans per request:
        # fastapi.dependencies, fastapi.endpoint, GET /non_async_threadpool, and one internal span.
        # TODO: after support httpx, the expected value will be 7.
        assert len(spans) == 6

        span_filter = (  # noqa: E731
            lambda span: span.n == "sdk" and span.data["sdk"]["name"] == "test"
        )
        test_span = get_first_span_by_filter(spans, span_filter)
        assert test_span

        span_filter = lambda span: span.n == "asgi"  # noqa: E731
        asgi_span = get_first_span_by_filter(spans, span_filter)
        assert asgi_span

        assert test_span.t == asgi_span.t
        assert test_span.s == asgi_span.p

        assert result.headers["X-INSTANA-T"] == hex_id(asgi_span.t)
        assert result.headers["X-INSTANA-S"] == hex_id(asgi_span.s)
        assert result.headers["Server-Timing"] == f"intid;desc={hex_id(asgi_span.t)}"

        assert not asgi_span.ec
        assert asgi_span.data["http"]["host"] == "testserver"
        assert asgi_span.data["http"]["path"] == "/non_async_threadpool"
        assert asgi_span.data["http"]["path_tpl"] == "/non_async_threadpool"
        assert asgi_span.data["http"]["method"] == "GET"
        assert asgi_span.data["http"]["status"] == 200

        assert not asgi_span.data["http"]["error"]
        assert not asgi_span.data["http"]["params"]

    def test_w3c_traceparent_upstream_context(self) -> None:
        """Regression test for FastAPI >= 0.142.0 + Instana AutoTrace (issue #879).

        FastAPI's native telemetry/_asgi.py middleware calls
        tracer.start_span(name, context=parent, ...) where `parent` is an OTel
        Context built from an incoming W3C traceparent header.

        Before the fix in tracer.py, this raised:
            TypeError: parent_context must be an Instana SpanContext or None.
        causing HTTP 500 on every request that carried an upstream traceparent header.

        After the fix, the OTel SpanContext is wrapped into an Instana SpanContext,
        the upstream trace_id is preserved, and the request succeeds with HTTP 200.
        """
        # Simulates an upstream Instana- or OTel-instrumented service that injects
        # a W3C traceparent header into its outgoing HTTP request.
        upstream_trace_id_hex = "4bf92f3577b34da6a3ce929d0e0e4736"  # 128-bit
        upstream_span_id_hex = "00f067aa0ba902b7"                   # 64-bit
        traceparent = f"00-{upstream_trace_id_hex}-{upstream_span_id_hex}-01"

        # raise_server_exceptions=False so a 500 is captured as a response,
        # not re-raised as a Python exception in the test process.
        no_exc_client = TestClient(fastapi_server, raise_server_exceptions=False)
        result = no_exc_client.get("/", headers={"traceparent": traceparent})

        # Must NOT return 500 — that would mean the TypeError is still present.
        assert result.status_code == 200, (
            f"Expected HTTP 200 but got {result.status_code}. "
            "This indicates the TypeError: parent_context must be an Instana "
            "SpanContext or None. is still present in tracer.start_span()."
        )

        # Instana must still propagate its own trace context in the response.
        assert "X-INSTANA-T" in result.headers
        assert "X-INSTANA-S" in result.headers
        assert "Server-Timing" in result.headers

        spans = self.recorder.queued_spans()
        # 1 asgi span + at least 3 fastapi.* OTel SDK spans (dependencies, endpoint,
        # serialization) + 1 orphan OTel HTTP entry span = 5 minimum.
        assert len(spans) >= 5, (
            f"Expected at least 5 spans (asgi + 4 fastapi OTel), got {len(spans)}"
        )

        span_filter = lambda span: span.n == "asgi"  # ruff: ignore[E731]
        asgi_span = get_first_span_by_filter(spans, span_filter)
        assert asgi_span, "ASGI span must be present"

        # The upstream 128-bit trace ID lower 64 bits must be preserved in asgi_span.t.
        # Instana stores lower 64 bits as an integer trace_id.
        assert hex_id(asgi_span.t) == upstream_trace_id_hex[-16:], (
            f"Expected asgi_span.t lower 64 bits to match upstream "
            f"({upstream_trace_id_hex[-16:]}), got {hex_id(asgi_span.t)}"
        )

        # The full 128-bit trace ID must be preserved in asgi_span.lt (long_trace_id).
        # Instana stores it as an integer; compare via hex conversion.
        assert asgi_span.lt is not None, "ASGI span must carry a long_trace_id (lt)"
        assert hex(asgi_span.lt)[2:] == upstream_trace_id_hex, (
            f"Expected asgi_span.lt to be the full 128-bit trace ID "
            f"({upstream_trace_id_hex}), got {hex(asgi_span.lt)[2:]}"
        )

        # Parent must be the upstream span ID.
        assert asgi_span.p is not None, "ASGI span must have a parent_id"
        assert hex_id(asgi_span.p) == upstream_span_id_hex, (
            f"Expected parent_id {upstream_span_id_hex}, got {hex_id(asgi_span.p)}"
        )

    def test_suppression_x_instana_l_0(self) -> None:
        result = self.client.get("/", headers={"X-INSTANA-L": "0"})

        assert result.status_code == 200
        assert result.headers["X-INSTANA-L"] == "0"
        assert "X-INSTANA-T" not in result.headers
        assert "X-INSTANA-S" not in result.headers
        assert "Server-Timing" not in result.headers

        # Only the asgi span is asserted: FastAPI >= 0.115.0 emits OTel sdk spans
        # through the global provider and their suppression is out of scope here.
        spans = self.recorder.queued_spans()
        assert not get_spans_by_filter(spans, lambda span: span.n == "asgi")

    def test_suppression_x_instana_l_0_with_traceparent_without_tracestate(
        self,
    ) -> None:
        trace_id_hex = "4bf92f3577b34da6a3ce929d0e0e4736"
        parent_id_hex = "00f067aa0ba902b7"
        headers = {
            "X-INSTANA-L": "0",
            "traceparent": f"00-{trace_id_hex}-{parent_id_hex}-00",
        }

        result = self.client.get("/", headers=headers)

        assert result.status_code == 200
        assert result.headers["X-INSTANA-L"] == "0"
        assert "X-INSTANA-T" not in result.headers
        assert "X-INSTANA-S" not in result.headers
        assert "Server-Timing" not in result.headers
        assert "tracestate" not in result.headers
        assert result.headers["traceparent"].startswith(f"00-{trace_id_hex}-")
        assert result.headers["traceparent"].endswith("-00")

        spans = self.recorder.queued_spans()
        assert not get_spans_by_filter(spans, lambda span: span.n == "asgi")

    def test_suppression_traceparent_sampled_flag_0_without_x_instana_l(self) -> None:
        trace_id_hex = "4bf92f3577b34da6a3ce929d0e0e4736"
        parent_id_hex = "00f067aa0ba902b7"
        headers = {
            "traceparent": f"00-{trace_id_hex}-{parent_id_hex}-00",
            "X-INSTANA-T": "1234567890abcdef",
            "X-INSTANA-S": "fedcba0987654321",
        }

        result = self.client.get("/", headers=headers)

        assert result.status_code == 200
        assert result.headers["X-INSTANA-L"] == "0"
        assert "X-INSTANA-T" not in result.headers
        assert "X-INSTANA-S" not in result.headers
        assert "Server-Timing" not in result.headers
        assert "tracestate" not in result.headers
        assert result.headers["traceparent"] == f"00-{trace_id_hex}-{parent_id_hex}-00"

        spans = self.recorder.queued_spans()
        assert not get_spans_by_filter(spans, lambda span: span.n == "asgi")

    def test_traceparent_sampled_flag_1_without_x_instana_l(self) -> None:
        trace_id_hex = "4bf92f3577b34da6a3ce929d0e0e4736"
        parent_id_hex = "00f067aa0ba902b7"
        headers = {"traceparent": f"00-{trace_id_hex}-{parent_id_hex}-01"}

        result = self.client.get("/", headers=headers)

        assert result.status_code == 200
        assert result.headers["traceparent"].startswith(f"00-{trace_id_hex}-")
        assert result.headers["traceparent"].endswith("-01")
        assert result.headers["tracestate"].startswith("in=")

        spans = self.recorder.queued_spans()
        assert get_spans_by_filter(spans, lambda span: span.n == "asgi")
