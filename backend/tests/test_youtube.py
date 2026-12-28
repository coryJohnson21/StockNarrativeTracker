import asyncio
import json

import pytest

from app.services import youtube

TEXT = "Markets rallied after the report. " * 10


def _track(name, tlang=None):
    url = f"https://www.youtube.com/api/timedtext?v=x&lang=en&name={name}"
    return [{"ext": "json3", "url": url + (f"&tlang={tlang}" if tlang else "")}]


@pytest.fixture
def fetched(monkeypatch):
    urls = []

    async def fetch(url):
        urls.append(url)
        return json.dumps({"events": [{"segs": [{"utf8": TEXT}]}]})

    monkeypatch.setattr(youtube, "_fetch_caption_track", fetch)
    monkeypatch.setattr(youtube, "_captions_blocked_until", 0.0)
    return urls


def _captions(**info):
    return asyncio.run(youtube.get_captions(info))


def test_automatic_captions_keep_the_space_between_lines():
    raw = json.dumps({"events": [
        {"tStartMs": 0},
        {"segs": [{"utf8": "the bullish"}, {"utf8": " narrative"}, {"utf8": " has"}]},
        {"segs": [{"utf8": "\n"}]},
        {"segs": [{"utf8": "worked for\na long"}, {"utf8": " time"}]},
        {"segs": [{"utf8": "and"}]},
    ]})
    assert youtube._parse_json3(raw) == "the bullish narrative has worked for a long time and"


def test_original_captions_win_over_a_translated_dub(fetched):
    auto = {"en": _track("dub", tlang="en"), "en-orig": _track("original")}
    assert _captions(automatic_captions=auto) == TEXT.strip()
    assert len(fetched) == 1 and "name=original" in fetched[0]


def test_translated_captions_are_never_requested(fetched):
    assert _captions(automatic_captions={"en": _track("dub", tlang="en")}) is None
    assert fetched == []


def test_plain_english_captions_still_work(fetched):
    assert _captions(automatic_captions={"en": _track("plain")}) == TEXT.strip()


def test_uploaded_captions_win_over_automatic_ones(fetched):
    _captions(subtitles={"en": _track("uploaded")}, automatic_captions={"en-orig": _track("auto")})
    assert "name=uploaded" in fetched[0]


def test_audio_download_leaves_the_player_client_to_yt_dlp(monkeypatch, tmp_path):
    seen = {}

    class YDL:
        def __init__(self, opts):
            seen.update(opts)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def download(self, urls):
            (tmp_path / "a.mp3").write_bytes(b"x")

    monkeypatch.setattr(youtube.yt_dlp, "YoutubeDL", YDL)
    monkeypatch.setattr(youtube.settings, "temp_dir", str(tmp_path))
    assert asyncio.run(youtube.download_audio("https://y/x", str(tmp_path / "a"))).endswith("a.mp3")
    assert "extractor_args" not in seen
