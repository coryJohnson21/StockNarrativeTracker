"""X (Twitter) API v2 client.

Reads public posts via the recent-search endpoint using an app-only bearer token.
Unlike Reddit there is no anonymous fallback -- X serves nothing without a token --
so a missing token is a hard "not configured" state rather than a degraded mode.

Posts are short, so a single post is thin material for the extraction pass. We
attach the author handle and any quoted/referenced text we get back, and the
poller batches a feed's posts so extraction sees a run of posts at once.
"""
import logging
import re
from typing import Optional

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

_API = "https://api.x.com/2"
# X rejects handles outside this shape; checked before we spend a request.
_HANDLE_RE = re.compile(r"^[A-Za-z0-9_]{1,15}$")

# Fields we ask for. `public_metrics` lets the UI show reach, and
# `referenced_tweets` tells us a post is a retweet so we can skip pure echoes.
#
# `note_tweet` is essential, not optional: for long posts X truncates the standard
# `text` field at ~280 characters and puts the real body here. Without it a thread
# recapping twenty tickers arrives as its opening line, and extraction sees almost
# nothing. (Observed: one 8,282-character post arrived as 278 characters.)
_TWEET_FIELDS = "created_at,public_metrics,referenced_tweets,author_id,lang,note_tweet"
_EXPANSIONS = "author_id"
_USER_FIELDS = "username,name,verified"


class XNotConfigured(RuntimeError):
    """Raised when no bearer token is set, so callers can report it distinctly
    from a network or auth failure."""


class XRateLimited(RuntimeError):
    """X returned 429. Carries the reset epoch when X supplied one so the caller
    can say when it is worth retrying instead of hammering a spent cap."""

    def __init__(self, message: str, reset_at: Optional[int] = None):
        super().__init__(message)
        self.reset_at = reset_at


def valid_handle(handle: str) -> bool:
    return bool(_HANDLE_RE.match(handle.strip().lstrip("@")))


def normalize_handle(handle: str) -> str:
    return handle.strip().lstrip("@")


def _headers() -> dict:
    if not settings.has_x:
        raise XNotConfigured(
            "No X bearer token configured. Set X_BEARER_TOKEN in backend/.env "
            "(X developer console -> your App -> Keys and tokens -> Bearer Token)."
        )
    return {
        "Authorization": f"Bearer {settings.x_bearer_token.strip()}",
        "User-Agent": "Murmur/1.0 (financial media research tool)",
    }


def build_query(kind: str, value: str) -> str:
    """Turn a feed into an X search query.

    Retweets are excluded in both cases: a retweet carries no new words, so
    ingesting it would double-count one opinion under two sources.
    """
    if kind == "account":
        return f"from:{normalize_handle(value)} -is:retweet"
    return f"({value}) -is:retweet" if "-is:retweet" not in value else value


async def search_posts(
    kind: str,
    value: str,
    *,
    max_results: Optional[int] = None,
    since_id: Optional[str] = None,
) -> list[dict]:
    """Recent posts for one feed, newest first, as {id, url, title, text, ...}.

    `since_id` asks X only for posts newer than the last one we stored, which is
    what keeps a poll from re-reading (and re-billing) the same posts.
    """
    limit = max_results or settings.x_max_results
    params = {
        "query": build_query(kind, value),
        # X requires 10..100 here; anything smaller is a 400.
        "max_results": max(10, min(int(limit), 100)),
        "tweet.fields": _TWEET_FIELDS,
        "expansions": _EXPANSIONS,
        "user.fields": _USER_FIELDS,
    }
    if since_id:
        params["since_id"] = since_id

    async with httpx.AsyncClient() as client:
        resp = await client.get(
            f"{_API}/tweets/search/recent", params=params, headers=_headers(), timeout=20.0
        )

    if resp.status_code == 429:
        reset = resp.headers.get("x-rate-limit-reset")
        raise XRateLimited(
            "X rate limit reached for this token. Free-tier projects cannot read "
            "posts at all; Basic and above can. Check your plan's monthly post cap.",
            reset_at=int(reset) if reset and reset.isdigit() else None,
        )
    if resp.status_code == 402:
        # The token authenticated fine -- the project just has no credit to spend.
        # Worth its own message, since a bare "payment required" reads like a
        # billing problem with this app rather than an empty X balance.
        raise RuntimeError(
            "X accepted the token but the project has no credits (402). X is "
            "pay-per-use: buy credits in the developer console (Billing), then "
            "retry. Post reads are about $0.005 each."
        )
    if resp.status_code in (401, 403):
        raise RuntimeError(
            f"X rejected the bearer token ({resp.status_code}). Confirm the token is "
            "current (regenerating it in the console invalidates the old one) and that "
            "your project tier allows reading posts."
        )
    resp.raise_for_status()
    payload = resp.json()

    users = {u["id"]: u for u in payload.get("includes", {}).get("users", [])}
    results = []
    for post in payload.get("data", []):
        # Prefer the untruncated long-post body when X supplies one; `text` is
        # capped at ~280 chars and ends mid-sentence for anything longer.
        note = (post.get("note_tweet") or {}).get("text")
        text = (note or post.get("text") or "").strip()
        if not text:
            continue
        author = users.get(post.get("author_id"), {})
        handle = author.get("username") or normalize_handle(value)
        metrics = post.get("public_metrics") or {}
        # Give the extraction pass the handle: "NVDA is going to rip" reads very
        # differently depending on who said it, and the model uses the attribution.
        body = f"@{handle} posted on X:\n{text}"
        results.append(
            {
                "id": post["id"],
                "url": f"https://x.com/{handle}/status/{post['id']}",
                # Posts have no title; the first line doubles as one in list views.
                "title": text.split("\n")[0][:200],
                "text": body,
                "handle": handle,
                "created_at": post.get("created_at"),
                "lang": post.get("lang"),
                "like_count": metrics.get("like_count"),
                "repost_count": metrics.get("retweet_count"),
                "view_count": metrics.get("impression_count"),
            }
        )
    return results


async def verify_credentials() -> dict:
    """Cheap probe used by the settings UI to tell a working token from a bad one
    without waiting for a poll to fail."""
    if not settings.has_x:
        return {"configured": False, "ok": False, "detail": "No X_BEARER_TOKEN set"}
    try:
        await search_posts("search", "$SPY", max_results=10)
        return {"configured": True, "ok": True, "detail": "Token accepted; post reads are working"}
    except XRateLimited as e:
        # The token is valid -- it authenticated far enough to be rate limited.
        return {"configured": True, "ok": False, "rate_limited": True, "detail": str(e), "reset_at": e.reset_at}
    except Exception as e:
        return {"configured": True, "ok": False, "detail": str(e)}
