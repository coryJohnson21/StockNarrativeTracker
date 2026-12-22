from pydantic_settings import BaseSettings
from typing import List


class Settings(BaseSettings):
    database_url: str = "postgresql+asyncpg://narrativetracker:narrativetracker@localhost:5432/narrativetracker"
    openai_api_key: str = ""
    cors_origins: List[str] = ["http://localhost:3000"]
    environment: str = "development"
    temp_dir: str = "/tmp/narrativetracker"
    sec_contact_email: str = "admin@example.com"
    sec_scan_interval_hours: int = 24
    podcast_poll_interval_minutes: int = 60
    reddit_poll_interval_minutes: int = 120
    # Set ENABLE_AUTO_INGEST=true in .env to allow periodic podcast/Reddit
    # polling + market data refresh. Defaults to false to avoid unexpected spend.
    enable_auto_ingest: bool = False
    # Separate switch just for the daily SEC filing scan (new S&P 500
    # 10-K/10-Q/8-K filings only -- never backfills), independent of the
    # podcast/Reddit auto-ingest above.
    enable_auto_sec_scan: bool = False
    # Optional Reddit "script" app credentials (reddit.com/prefs/apps). With them,
    # posts and comments come from the official OAuth API; without them we fall
    # back to the public Atom feed, which Reddit still serves but which has no
    # comments and is subject to anti-bot blocking.
    reddit_client_id: str = ""
    reddit_client_secret: str = ""
    x_poll_interval_minutes: int = 240
    # X (Twitter) API v2 app-only bearer token, from the X developer console:
    # developer.x.com -> Project -> your App -> "Keys and tokens" -> Bearer Token.
    # App-only auth is all we need: we read public posts and never act as a user.
    # Without it the X section still lists feeds but every poll fails -- X has no
    # anonymous fallback the way Reddit's Atom feed does, so there is nothing to
    # degrade to. X is pay-per-use (prepaid credits, ~$0.005 per post read); a
    # project with no credits gets 402 on reads.
    x_bearer_token: str = ""
    # Ceiling on posts pulled per feed per poll -- a backstop, not a budget. X bills
    # per post RETURNED ($0.005 each, pay-per-use), and since_id means a poll only
    # ever returns genuinely new posts, so a generous ceiling costs nothing extra
    # while stopping a busy account's backlog from being truncated.
    x_max_results: int = 50
    # Shared secret for POST /api/newsletters/inbound, sent by the inbound-email
    # provider as the HTTP Basic password or an X-Webhook-Secret header. The endpoint
    # refuses everything while this is unset.
    newsletter_webhook_secret: str = ""
    # Comma-separated From addresses or @domains allowed to submit newsletters; empty
    # accepts anyone who knows the inbound address. A manual forward comes from you,
    # but a mail filter's auto-forward keeps the newsletter's own From address.
    newsletter_allowed_senders: str = ""
    # A dedicated Gmail inbox to poll for newsletters over IMAP, and its Google app
    # password (not the account password). Polling is off while either is empty; it
    # needs neither the webhook above nor a public URL.
    newsletter_email: str = ""
    newsletter_email_password: str = ""
    newsletter_poll_interval_minutes: int = 30

    @property
    def has_newsletter_inbox(self) -> bool:
        return bool(self.newsletter_email.strip() and self.newsletter_email_password.strip())

    @property
    def has_x(self) -> bool:
        """Whether X ingestion is usable. Checked before polling so a missing token
        surfaces as a clear 'not configured' state instead of a 401 per feed."""
        return bool(self.x_bearer_token.strip())

    @property
    def has_openai(self) -> bool:
        """Whether an OpenAI key is configured at all.

        A deployment can be run with the key deliberately left out -- a read-only
        instance serving already-ingested data can then spend nothing, because
        there is no key present to spend, rather than relying on every calling
        path being blocked. Features that need the API check this and skip
        themselves instead of raising, so a missing key costs some AI-written
        prose rather than the whole page."""
        return bool(self.openai_api_key.strip())

    class Config:
        env_file = ".env"
        extra = "ignore"


settings = Settings()
