"""Curated starter set for onboarding: a few tickers and shows per GICS sector.

Sector names match the "GICS Sector" column of sp500_constituents.csv, so a ticker's
sector can be used to look up its shows. Podcast URLs came from Apple's directory and
YouTube channel ids from the channel pages; every feed was checked on 2026-12-21.

Kept short on purpose: each episode costs a transcription plus extraction, and
subscribing here also signs the feed up for the hourly poller.
"""
from typing import TypedDict


class StarterFeed(TypedDict):
    label: str
    url: str
    source_type: str  # "youtube" or "podcast", as stored on PodcastFeed


class StarterSector(TypedDict):
    tickers: list[str]
    feeds: list[StarterFeed]


def _podcast(label: str, url: str) -> StarterFeed:
    return {"label": label, "url": url, "source_type": "podcast"}


def _youtube(label: str, channel_id: str) -> StarterFeed:
    # Same URL shape services/youtube.resolve_channel returns, so a channel added
    # by hand and one added here dedupe against each other.
    return {
        "label": label,
        "url": f"https://www.youtube.com/feeds/videos.xml?channel_id={channel_id}",
        "source_type": "youtube",
    }


_OMNY_BLOOMBERG = "https://www.omnycontent.com/d/playlist/e73c998e-6e60-432f-8610-ae210140c5b1"

_BLOOMBERG_TECH = _podcast(
    "Bloomberg Tech",
    f"{_OMNY_BLOOMBERG}/41764a4f-fc64-4e11-89ba-ae7c0030ab5e/9caafc41-289c-4115-995d-ae7c0030ab75/podcast.rss",
)
_ENERGY_GANG = _podcast("Energy Gang", "https://rss.art19.com/the-energy-gang")
_MODERN_RETAIL = _podcast("The Modern Retail Podcast", "https://feeds.megaphone.fm/DIGI7307234532")

# Broad market shows everyone gets, whatever they picked.
GENERAL_FEEDS: list[StarterFeed] = [
    _youtube("The Compound", "UCBRpqrzuuqE8TZcWw75JSdw"),
    _youtube("Yahoo Finance", "UCEAZeUIeJs0IjQiqTCdVSIg"),
    _podcast(
        "Odd Lots",
        f"{_OMNY_BLOOMBERG}/8a94442e-5a74-4fa2-8b8d-ae27003a8d6b/982f5071-765c-403d-969d-ae27003a8d83/podcast.rss",
    ),
]

STARTER_SECTORS: dict[str, StarterSector] = {
    "Communication Services": {
        "tickers": ["GOOGL", "META", "NFLX", "DIS"],
        "feeds": [
            _BLOOMBERG_TECH,
            _podcast("The Town with Matthew Belloni", "https://feeds.megaphone.fm/the-town-with-matthew-belloni"),
        ],
    },
    "Consumer Discretionary": {
        "tickers": ["AMZN", "TSLA", "HD", "MCD"],
        "feeds": [_MODERN_RETAIL],
    },
    "Consumer Staples": {
        "tickers": ["WMT", "COST", "PG", "KO"],
        "feeds": [_MODERN_RETAIL],
    },
    "Energy": {
        "tickers": ["XOM", "CVX", "COP", "SLB"],
        "feeds": [
            _ENERGY_GANG,
            _podcast("Columbia Energy Exchange", "https://columbiaenergyexchange.libsyn.com/rss"),
        ],
    },
    "Financials": {
        "tickers": ["JPM", "BAC", "GS", "V"],
        "feeds": [
            _podcast(
                "Money Stuff: The Podcast",
                f"{_OMNY_BLOOMBERG}/ee4336cb-155f-4488-90e0-b1400134e40e/77e6a3a7-290d-4a82-8164-b14001353ef2/podcast.rss",
            ),
            _podcast("Animal Spirits Podcast", "https://feeds.megaphone.fm/TCP6464651487"),
        ],
    },
    "Health Care": {
        "tickers": ["LLY", "UNH", "JNJ", "ABBV"],
        "feeds": [
            _podcast("The Readout Loud", "https://feeds.megaphone.fm/thereadoutloud"),
            _podcast("BioCentury This Week", "https://rss.buzzsprout.com/1035190.rss"),
        ],
    },
    "Industrials": {
        "tickers": ["GE", "CAT", "RTX", "BA"],
        "feeds": [_podcast("Aviation Week's Check 6 Podcast", "https://aviationweek.libsyn.com/rss")],
    },
    "Information Technology": {
        "tickers": ["NVDA", "MSFT", "AAPL", "AVGO"],
        "feeds": [_BLOOMBERG_TECH],
    },
    "Materials": {
        "tickers": ["LIN", "FCX", "NEM", "SHW"],
        "feeds": [_podcast("Mining Stock Daily", "https://anchor.fm/s/53ceee8/podcast/rss")],
    },
    "Real Estate": {
        "tickers": ["PLD", "AMT", "EQIX", "SPG"],
        "feeds": [
            _podcast(
                "The TreppWire Podcast: A Commercial Real Estate Show",
                "https://anchor.fm/s/fc27bcec/podcast/rss",
            )
        ],
    },
    "Utilities": {
        "tickers": ["NEE", "SO", "CEG", "DUK"],
        "feeds": [
            _podcast("Catalyst with Shayle Kann", "https://feeds.megaphone.fm/catalyst"),
            _ENERGY_GANG,
        ],
    },
}
