"""Authentication for the Zendesk API."""

from __future__ import annotations

from singer_sdk.authenticators import OAuthAuthenticator, SingletonMeta
from singer_sdk.helpers._util import utc_now

DEFAULT_OAUTH_SCOPE = "read"
DEFAULT_OAUTH_TOKEN_EXPIRES_IN = 3600
# Renew this many seconds before the token expires, so a request never goes
# out with a token that expires on the way.
TOKEN_EXPIRY_MARGIN = 120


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
            auth_endpoint=f"https://{stream.config['subdomain']}.zendesk.com/oauth/tokens",
        )
