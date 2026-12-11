"""Authentication for the Zendesk API."""

from __future__ import annotations

import re

import backoff
import requests
from singer_sdk.authenticators import OAuthAuthenticator, SingletonMeta
from singer_sdk.exceptions import ConfigValidationError
from singer_sdk.helpers._util import utc_now

DEFAULT_OAUTH_SCOPE = "read"
DEFAULT_OAUTH_TOKEN_EXPIRES_IN = 3600
# Renew this many seconds before the token expires, so a request never goes
# out with a token that expires on the way.
TOKEN_EXPIRY_MARGIN = 120
TOKEN_REQUEST_TIMEOUT = 60
# A run requests a new token about once an hour, so one failed token request
# would otherwise end a sync that has been running for hours.
TOKEN_REQUEST_MAX_TRIES = 5
SUBDOMAIN_RE = re.compile(r"[a-z0-9]([a-z0-9-]*[a-z0-9])?", re.IGNORECASE)


def zendesk_base_url(subdomain: str) -> str:
    """Return the root URL of a Zendesk account.

    Credentials are sent to this host, so the subdomain must be a plain host
    label: anything else (dots, slashes, ``@``, ...) could point the requests
    at another host.
    """
    if not isinstance(subdomain, str) or not SUBDOMAIN_RE.fullmatch(subdomain):
        msg = f"Invalid Zendesk subdomain {subdomain!r}: expected only letters, digits and hyphens."
        raise ConfigValidationError(msg)
    return f"https://{subdomain}.zendesk.com"


class _RetriableTokenRequestError(Exception):
    """The token endpoint answered with a status worth retrying (429 or 5xx)."""


class ZendeskOAuthAuthenticator(OAuthAuthenticator, metaclass=SingletonMeta):
    """OAuth client credentials flow, for server-side jobs with no user present.

    Zendesk issues no refresh token for this flow: the access token is short
    lived and a new one is requested with the client credentials whenever it is
    about to expire. One instance is shared by all streams, so a run requests
    one token at a time instead of one per stream.
    """

    @property
    def oauth_request_body(self) -> dict:
        """Return the body of the token request."""
        return {
            "grant_type": "client_credentials",
            "client_id": self.config["client_id"],
            "client_secret": self.config["client_secret"],
            "scope": self.config.get("oauth_scope") or DEFAULT_OAUTH_SCOPE,
            # Always sent: OAuth clients created before 2026-04-30 have no
            # default lifetime and would otherwise issue a non-expiring token.
            "expires_in": self.config.get("oauth_token_expires_in") or DEFAULT_OAUTH_TOKEN_EXPIRES_IN,
        }

    def update_access_token(self) -> None:
        """Request a new access token.

        Same as the SDK implementation, except that redirects are not followed:
        the request carries the client secret, which must only ever be sent to
        the Zendesk token endpoint.

        Network errors, 429 and 5xx answers are retried. Rejected credentials
        (4xx) and redirects are not: retrying cannot fix them.

        Raises:
            RuntimeError: When the token request is redirected or fails.
        """
        request_time = utc_now()
        try:
            response = self._request_token()
        except (requests.ConnectionError, requests.Timeout, _RetriableTokenRequestError) as ex:
            msg = f"Failed OAuth login after {TOKEN_REQUEST_MAX_TRIES} attempts. {ex}"
            raise RuntimeError(msg) from ex
        if 300 <= response.status_code < 400:
            msg = f"Failed OAuth login, the token request was redirected (HTTP {response.status_code})."
            raise RuntimeError(msg)
        try:
            response.raise_for_status()
        except requests.HTTPError as ex:
            msg = f"Failed OAuth login, response was '{response.text[:500]}'. {ex}"
            raise RuntimeError(msg) from ex

        token_json = response.json()
        self.access_token = token_json["access_token"]
        # Zendesk echoes the lifetime it granted; fall back to the one requested.
        self.expires_in = int(token_json.get("expires_in") or self.oauth_request_body["expires_in"])
        self.last_refreshed = request_time
        self.logger.info("Received a Zendesk OAuth access token valid for %s seconds.", self.expires_in)

    @backoff.on_exception(
        backoff.expo,
        (requests.ConnectionError, requests.Timeout, _RetriableTokenRequestError),
        max_tries=TOKEN_REQUEST_MAX_TRIES,
        factor=2,
    )
    def _request_token(self) -> requests.Response:
        """Send the token request, without following redirects."""
        response = requests.post(
            self.auth_endpoint,
            headers=self._oauth_headers,
            data=self.oauth_request_payload,
            timeout=TOKEN_REQUEST_TIMEOUT,
            allow_redirects=False,
        )
        if response.status_code == 429 or response.status_code >= 500:
            msg = f"HTTP {response.status_code} from the token endpoint"
            raise _RetriableTokenRequestError(msg)
        return response

    def is_token_valid(self) -> bool:
        """Return whether the current token can still be used for a request."""
        if self.last_refreshed is None or not self.expires_in:
            return False
        age = (utc_now() - self.last_refreshed).total_seconds()
        return age < self.expires_in - TOKEN_EXPIRY_MARGIN

    @classmethod
    def create_for_stream(cls, stream) -> ZendeskOAuthAuthenticator:
        """Return the authenticator for the stream's Zendesk subdomain."""
        return cls(
            stream=stream,
            auth_endpoint=f"{zendesk_base_url(stream.config['subdomain'])}/oauth/tokens",
        )
