"""Zendesk tap class."""

from __future__ import annotations

from singer_sdk import Tap
from singer_sdk import typing as th  # JSON schema typing helpers

from tap_zendesk import streams


class TapZendesk(Tap):
    """Zendesk tap class."""

    name = "tap-zendesk"

    config_jsonschema = th.PropertiesList(
        th.Property(
            "client_id",
            th.StringType,
            description=(
                "Unique identifier of a confidential Zendesk OAuth client. With "
                "client_secret, makes the tap authenticate with the OAuth client "
                "credentials flow."
            ),
        ),
        th.Property(
            "client_secret",
            th.StringType,
            secret=True,  # Flag config as protected.
            description="Secret of the Zendesk OAuth client",
        ),
        th.Property(
            "oauth_scope",
            th.StringType,
            default="read",
            description="Space-separated scopes requested for the OAuth access token",
        ),
        th.Property(
            "oauth_token_expires_in",
            th.IntegerType,
            default=3600,
            description=(
                "Lifetime in seconds of each OAuth access token (300 to 172800). "
                "The tap requests a new one shortly before it expires."
            ),
        ),
        th.Property(
            "email",
            th.StringType,
            description="Email of the Zendesk user the API token belongs to (API token authentication)",
        ),
        th.Property(
            "api_token",
            th.StringType,
            secret=True,  # Flag config as protected.
            description=(
                "Zendesk API token, used with email when no OAuth client is set. "
                "Zendesk deactivates API tokens on 2027-04-30."
            ),
        ),
        th.Property(
            "subdomain",
            th.StringType,
            required=True,
            description="Project IDs to replicate",
        ),
        th.Property(
            "start_date",
            th.DateTimeType,
            description="The earliest record date to sync",
        ),
        th.Property(
            "end_date",
            th.DateTimeType,
            description="The latest record date to sync",
        ),
        th.Property(
            "min_remain_rate_limit",
            th.IntegerType,
            description="Sets a limit to the remain rate that the tap will not will not overtake (it will wait for the reset)",
        ),
        th.Property(
            "sideloading",
            th.ObjectType(th.Property('tickets', th.StringType)),
            description="Include extra data to an specific stream with sideloading (e.g. {'tickets': 'metric_events,slas'})",
        ),
        th.Property(
            "skip_unchanged_closed_tickets",
            th.BooleanType,
            default=False,
            description=(
                "Skip closed tickets whose updated_at did not move past the stored "
                "bookmark. The incremental ticket export filters on "
                "generated_timestamp, which Zendesk also bumps for system-side "
                "rewrites of closed tickets (e.g. custom field backfills) that "
                "change nothing; skipping them avoids re-fetching audits, comments "
                "and metrics for tickets that are immutable."
            ),
        ),
    ).to_dict()

    def discover_streams(self) -> list[streams.ZendeskStream]:
        """Return a list of discovered streams.

        Returns:
            A list of discovered streams.
        """
        return [
            streams.BrandsStream(self),
            streams.OrganizationsStream(self),
            streams.SlaPoliciesStream(self),
            streams.SatisfactionRatingsStream(self),
            streams.TagsStream(self),
            streams.TicketsStream(self),
            streams.TicketFieldsStream(self),
            streams.TicketEventsStream(self),
            streams.TicketAuditsStream(self),
            streams.TicketCommentsStream(self),
            streams.TicketMetricsStream(self),
            streams.TicketMetricEventsStream(self),
            streams.UsersStream(self),
            streams.GroupsStream(self),
        ]


if __name__ == "__main__":
    TapZendesk.cli()
