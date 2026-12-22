import asyncio
import uuid

import pytest

from app.models.models import Source
from app.tasks import podcast_poll, processing


class _Result:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value

    def all(self):
        return self.value


class _DB:
    def __init__(self, *values):
        self.values = list(values)
        self.statements = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def execute(self, stmt):
        self.statements.append(stmt)
        return _Result(self.values.pop(0))

    async def commit(self):
        pass


def _process(monkeypatch, info):
    """Run the YouTube pipeline with get_video_info returning (or raising) `info`."""
    source = Source(id=uuid.uuid4(), type="youtube", url="https://y/x", title="Live", source_metadata={"k": 1})
    stored = []

    async def get_info(url):
        if isinstance(info, Exception):
            raise info
        return info

    async def captions(info):
        return "transcript"

    async def store(db, source, text):
        stored.append(text)

    monkeypatch.setattr(processing, "AsyncSessionLocal", lambda: _DB(source))
    monkeypatch.setattr(processing, "get_video_info", get_info)
    monkeypatch.setattr(processing, "get_captions", captions)
    monkeypatch.setattr(processing, "_store_and_process", store)
    asyncio.run(processing.process_youtube_source(str(source.id)))
    return source, stored


@pytest.mark.parametrize("message", [
    "ERROR: [youtube] c41yLeJxO5Q: This live event will begin in 5 hours.",
    "ERROR: [youtube] c41yLeJxO5Q: This live event will begin in a few moments.",
    "ERROR: [youtube] c41yLeJxO5Q: Premieres in 2 days",
])
def test_upcoming_live_event_is_deferred_not_failed(monkeypatch, message):
    source, stored = _process(monkeypatch, Exception(message))
    assert source.status == "pending"
    assert source.error_message is None
    assert source.source_metadata == {"k": 1, "awaiting_live": True}
    assert stored == []


@pytest.mark.parametrize("live_status", ["is_upcoming", "is_live", "post_live"])
def test_unfinished_stream_is_deferred(monkeypatch, live_status):
    source, stored = _process(monkeypatch, {"live_status": live_status})
    assert source.status == "pending"
    assert stored == []


def test_finished_stream_is_processed(monkeypatch):
    _, stored = _process(monkeypatch, {"live_status": "was_live"})
    assert stored == ["transcript"]


def test_other_errors_still_fail(monkeypatch):
    source, _ = _process(monkeypatch, Exception("ERROR: [youtube] x: Private video"))
    assert source.status == "failed"
    assert "Private video" in source.error_message


def test_poll_retries_deferred_live_events(monkeypatch):
    source_id = uuid.uuid4()
    db = _DB([(source_id,)], [])
    processed = []

    async def process(sid):
        processed.append(sid)

    monkeypatch.setattr(podcast_poll, "AsyncSessionLocal", lambda: db)
    monkeypatch.setattr(podcast_poll, "process_youtube_source", process)
    asyncio.run(podcast_poll.poll_all_feeds())
    assert processed == [str(source_id)]
    assert "sources.status" in str(db.statements[0])
