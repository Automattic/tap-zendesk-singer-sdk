import logging
from datetime import timedelta
from unittest.mock import MagicMock, patch

import pytest
import requests
from singer_sdk import typing as th
from singer_sdk.authenticators import BasicAuthenticator
from singer_sdk.exceptions import ConfigValidationError

from tap_zendesk.auth import (
    TOKEN_EXPIRY_MARGIN,
    TOKEN_REQUEST_MAX_TRIES,
    ZendeskOAuthAuthenticator,
    zendesk_base_url,
)
from tap_zendesk.client import ZendeskStream
from tap_zendesk.tap import TapZendesk

OAUTH_CONFIG = {"subdomain": "example", "client_id": "etl_client", "client_secret": "s3cret"}


@pytest.fixture(autouse=True)
def fresh_authenticator():
    """The authenticator is a per-process singleton: drop it between tests."""
    ZendeskOAuthAuthenticator._SingletonMeta__single_instance = None
    yield
    ZendeskOAuthAuthenticator._SingletonMeta__single_instance = None


def _stream(config, name="dummy_stream"):
    tap = MagicMock()
    tap.config = config
    schema = th.PropertiesList(th.Property("id", th.StringType)).to_dict()
    stream = ZendeskStream(tap, name=name, schema=schema)
    stream.logger = logging.getLogger(name)
    return stream


def _token_response(token="token-1", expires_in=3600):
    response = MagicMock()
    response.status_code = 200
    response.json.return_value = {
        "access_token": token,
        "token_type": "bearer",
        "scope": "read",
        "expires_in": expires_in,
    }
    return response


def _authorization(stream):
    request = requests.Request("GET", "https://example.zendesk.com/api/v2/tickets").prepare()
    return stream.authenticator(request).headers["Authorization"]


def test_oauth_requests_client_credentials_token_and_sends_it_as_bearer():
    stream = _stream(OAUTH_CONFIG)
    with patch("singer_sdk.authenticators.requests.post", return_value=_token_response()) as post:
        assert _authorization(stream) == "Bearer token-1"

    assert post.call_args.args[0] == "https://example.zendesk.com/oauth/tokens"
    assert post.call_args.kwargs["data"] == {
        "grant_type": "client_credentials",
        "client_id": "etl_client",
        "client_secret": "s3cret",
        "scope": "read",
        "expires_in": 3600,
    }


def test_oauth_scope_and_token_lifetime_are_configurable():
    stream = _stream({**OAUTH_CONFIG, "oauth_scope": "tickets:read users:read", "oauth_token_expires_in": 900})
    with patch("singer_sdk.authenticators.requests.post", return_value=_token_response(expires_in=900)) as post:
        _authorization(stream)

    assert post.call_args.kwargs["data"]["scope"] == "tickets:read users:read"
    assert post.call_args.kwargs["data"]["expires_in"] == 900


def test_oauth_token_is_reused_across_requests_and_streams():
    first, second = _stream(OAUTH_CONFIG, "tickets"), _stream(OAUTH_CONFIG, "users")
    with patch("singer_sdk.authenticators.requests.post", return_value=_token_response()) as post:
        assert _authorization(first) == "Bearer token-1"
        assert _authorization(first) == "Bearer token-1"
        assert _authorization(second) == "Bearer token-1"

    assert post.call_count == 1


def test_oauth_token_is_renewed_shortly_before_it_expires():
    stream = _stream(OAUTH_CONFIG)
    responses = [_token_response("token-1"), _token_response("token-2")]
    with patch("singer_sdk.authenticators.requests.post", side_effect=responses) as post:
        assert _authorization(stream) == "Bearer token-1"
        authenticator = stream.authenticator

        # Still outside the safety margin: keep the token.
        authenticator.last_refreshed -= timedelta(seconds=3600 - TOKEN_EXPIRY_MARGIN - 5)
        assert _authorization(stream) == "Bearer token-1"

        # Inside the margin: request a new one before the old one expires.
        authenticator.last_refreshed -= timedelta(seconds=10)
        assert _authorization(stream) == "Bearer token-2"

    assert post.call_count == 2


def test_oauth_token_without_expires_in_uses_the_requested_lifetime():
    stream = _stream({**OAUTH_CONFIG, "oauth_token_expires_in": 900})
    response = _token_response()
    del response.json.return_value["expires_in"]
    with patch("singer_sdk.authenticators.requests.post", return_value=response):
        _authorization(stream)

    assert stream.authenticator.expires_in == 900


def test_oauth_token_request_failure_stops_the_run():
    stream = _stream(OAUTH_CONFIG)
    response = MagicMock()
    response.status_code = 401
    response.raise_for_status.side_effect = requests.HTTPError("401 Client Error")
    response.text = '{"error": "invalid_client"}'
    with patch("singer_sdk.authenticators.requests.post", return_value=response):
        with pytest.raises(RuntimeError, match="Failed OAuth login.*invalid_client"):
            _authorization(stream)


def test_oauth_token_request_rejected_credentials_are_not_retried():
    stream = _stream(OAUTH_CONFIG)
    response = MagicMock()
    response.status_code = 401
    response.raise_for_status.side_effect = requests.HTTPError("401 Client Error")
    response.text = '{"error": "invalid_client"}'
    with patch("singer_sdk.authenticators.requests.post", return_value=response) as post:
        with pytest.raises(RuntimeError, match="invalid_client"):
            _authorization(stream)

    assert post.call_count == 1


def _server_error(status_code=503):
    response = MagicMock()
    response.status_code = status_code
    return response


@pytest.mark.parametrize(
    "failure",
    [
        requests.ConnectionError("connection reset"),
        requests.Timeout("timed out"),
        _server_error(503),
        _server_error(429),
    ],
    ids=["connection-error", "timeout", "http-503", "http-429"],
)
def test_oauth_token_request_is_retried_after_a_transient_failure(failure):
    stream = _stream(OAUTH_CONFIG)
    with (
        patch("backoff._sync.time.sleep") as sleep,
        patch("singer_sdk.authenticators.requests.post", side_effect=[failure, failure, _token_response()]) as post,
    ):
        assert _authorization(stream) == "Bearer token-1"

    assert post.call_count == 3
    assert sleep.call_count == 2
    # Every attempt, not only the first, refuses redirects.
    assert all(call.kwargs["allow_redirects"] is False for call in post.call_args_list)


def test_oauth_token_request_gives_up_after_repeated_transient_failures():
    stream = _stream(OAUTH_CONFIG)
    with (
        patch("backoff._sync.time.sleep"),
        patch("singer_sdk.authenticators.requests.post", return_value=_server_error(503)) as post,
    ):
        with pytest.raises(RuntimeError, match=f"after {TOKEN_REQUEST_MAX_TRIES} attempts.*HTTP 503"):
            _authorization(stream)

    assert post.call_count == TOKEN_REQUEST_MAX_TRIES


def _api_response(status_code=200):
    response = MagicMock()
    response.status_code = status_code
    response.headers = {}
    response.json.return_value = {}
    response.reason = "Service Unavailable" if status_code >= 500 else "OK"
    response.content = b"{}"
    response.url = "https://example.zendesk.com/api/v2/tickets"
    return response


def test_retried_api_request_is_signed_again_with_a_fresh_token():
    """A retry replays the prepared request: it must not carry an expired token."""
    stream = _stream(OAUTH_CONFIG)
    stream.path = "/api/v2/tickets"
    sent_tokens = []

    def send(request, **_):
        sent_tokens.append(request.headers["Authorization"])
        if len(sent_tokens) == 1:
            # The first attempt fails, and the token expires before the retry.
            stream.authenticator.last_refreshed -= timedelta(seconds=3600)
            return _api_response(503)
        return _api_response(200)

    tokens = [_token_response("token-1"), _token_response("token-2")]
    with (
        patch("backoff._sync.time.sleep"),
        patch("singer_sdk.authenticators.requests.post", side_effect=tokens),
        patch.object(stream.requests_session, "send", side_effect=send),
        patch.object(stream, "_write_request_duration_log"),
    ):
        prepared = stream.build_prepared_request(method="GET", url="https://example.zendesk.com/api/v2/tickets")
        stream.request_decorator(stream._request)(prepared, None)

    assert sent_tokens == ["Bearer token-1", "Bearer token-2"]


def test_api_token_requests_are_still_signed_on_every_attempt():
    stream = _stream({"subdomain": "example", "email": "agent@example.com", "api_token": "tok"})
    stream.path = "/api/v2/tickets"
    sent = []
    with (
        patch.object(stream.requests_session, "send", side_effect=lambda r, **_: sent.append(r) or _api_response()),
        patch.object(stream, "_write_request_duration_log"),
    ):
        request = requests.Request("GET", "https://example.zendesk.com/api/v2/tickets").prepare()
        stream._request(request, None)

    assert sent[0].headers["Authorization"].startswith("Basic ")


def test_oauth_token_request_does_not_follow_redirects():
    stream = _stream(OAUTH_CONFIG)
    redirect = MagicMock()
    redirect.status_code = 302
    with patch("singer_sdk.authenticators.requests.post", return_value=redirect) as post:
        with pytest.raises(RuntimeError, match="redirected"):
            _authorization(stream)

    # The client secret is posted once, to Zendesk, and never forwarded.
    assert post.call_count == 1
    assert post.call_args.kwargs["allow_redirects"] is False
    redirect.json.assert_not_called()


@pytest.mark.parametrize("subdomain", ["example", "Example-Help", "a1", "x"])
def test_valid_subdomains_are_accepted(subdomain):
    assert zendesk_base_url(subdomain) == f"https://{subdomain}.zendesk.com"


@pytest.mark.parametrize(
    "subdomain",
    ["", "evil.example", "evil.example/", "evil.example#", "user@evil.example", "a b", "-lead", "trail-", "a/b", "a:443", None],
)
def test_subdomains_that_could_change_the_host_are_rejected(subdomain):
    with pytest.raises(ConfigValidationError, match="Invalid Zendesk subdomain"):
        zendesk_base_url(subdomain)


def test_invalid_subdomain_sends_no_credentials_anywhere():
    stream = _stream({**OAUTH_CONFIG, "subdomain": "evil.example/"})
    with patch("singer_sdk.authenticators.requests.post") as post:
        with pytest.raises(ConfigValidationError, match="Invalid Zendesk subdomain"):
            stream.authenticator
        with pytest.raises(ConfigValidationError, match="Invalid Zendesk subdomain"):
            stream.url_base

    post.assert_not_called()


def test_api_token_is_used_when_no_oauth_client_is_configured():
    stream = _stream({"subdomain": "example", "email": "bot@example.com", "api_token": "tok"})
    with patch("singer_sdk.authenticators.requests.post") as post:
        authenticator = stream.authenticator
        header = _authorization(stream)

    assert isinstance(authenticator, BasicAuthenticator)
    assert header.startswith("Basic ")
    post.assert_not_called()


def test_oauth_wins_when_both_kinds_of_credentials_are_configured():
    stream = _stream({**OAUTH_CONFIG, "email": "bot@example.com", "api_token": "tok"})
    with patch("singer_sdk.authenticators.requests.post", return_value=_token_response()):
        assert _authorization(stream) == "Bearer token-1"


@pytest.mark.parametrize(
    "config",
    [
        {"subdomain": "example"},
        {"subdomain": "example", "client_id": "etl_client"},
        {"subdomain": "example", "client_secret": "s3cret"},
        {"subdomain": "example", "api_token": "tok"},
        {"subdomain": "example", "email": "bot@example.com"},
    ],
)
def test_incomplete_credentials_are_rejected(config):
    with pytest.raises(ConfigValidationError, match="client_id and client_secret"):
        _stream(config).authenticator


def test_tap_accepts_oauth_config_without_api_token():
    tap = TapZendesk(config=OAUTH_CONFIG, parse_env_config=False)
    assert tap.config["oauth_scope"] == "read"
    assert tap.config["oauth_token_expires_in"] == 3600
    assert "client_secret" in {
        name for name, prop in tap.config_jsonschema["properties"].items() if prop.get("secret")
    }
