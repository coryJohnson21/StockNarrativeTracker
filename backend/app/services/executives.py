"""Who runs each watchlist company, and whether a podcast episode has one of them as a
guest rather than merely talking about them."""
import re
import unicodedata
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.models import CompanyExecutive, Stock, StockMention
from app.services.market_data import fetch_company_officers
from app.services.speakers import company_key, is_executive_role

MAX_EXECUTIVES_PER_COMPANY = 3
REFRESH_AFTER = timedelta(days=7)
# How far back a captured first-hand remark still counts as evidence of who runs a company.
SPEAKER_LOOKBACK = timedelta(days=180)

_HONORIFICS = {"mr", "mrs", "ms", "miss", "dr", "prof", "sir", "dame"}
_SUFFIXES = {"jr", "sr", "ii", "iii", "iv", "phd", "md", "cpa", "cfa", "jd", "mba", "esq"}

# Short forms that don't share their first three letters with the full name; the
# ones that do (Tim/Timothy, Dan/Daniel) need no entry.
_NICKNAMES = {
    "bill": "william", "bob": "robert", "jim": "james", "mike": "michael", "tom": "thomas",
    "joe": "joseph", "ed": "edward", "tony": "anthony", "chuck": "charles", "rick": "richard",
    "dick": "richard", "liz": "elizabeth", "beth": "elizabeth", "jack": "john", "hank": "henry",
    "kate": "katherine", "ted": "theodore", "larry": "lawrence", "jeff": "geoffrey",
}

# Companies whose listed name isn't what people call them.
_SPOKEN_COMPANY = {"alphabet": "google"}


def _fold(text: str) -> str:
    """Lowercase, without accents or typographic quotes."""
    text = unicodedata.normalize("NFKD", text.replace("\u2019", "'"))
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def _letters(word: str) -> str:
    return re.sub(r"[^a-z0-9]", "", _fold(word))


def clean_name(raw: str) -> Optional[str]:
    """"Mr. Timothy D. Cook Ph.D." -> "Timothy Cook". None without a first and last name."""
    words = re.sub(r"\([^)]*\)", " ", raw).split(",")[0].split()
    words = [w for w in words if _letters(w) not in _HONORIFICS | _SUFFIXES]
    if len(words) > 2:
        words = [words[0], *(w for w in words[1:-1] if len(_letters(w)) > 1), words[-1]]
    return " ".join(words) if len(words) >= 2 else None


def _same_first_name(a: str, b: str) -> bool:
    a, b = _letters(a), _letters(b)
    if _NICKNAMES.get(a, a) == _NICKNAMES.get(b, b):
        return True
    return min(len(a), len(b)) >= 3 and a[:3] == b[:3]


def same_person(a: str, b: str) -> bool:
    """Whether two names within one company are the same person: "Jen-Hsun Huang" and
    "Jensen Huang". Loose on first names, so only use it with the company known."""
    a_words, b_words = a.split(), b.split()
    return _letters(a_words[-1]) == _letters(b_words[-1]) and _same_first_name(a_words[0], b_words[0])


def _role_rank(role: str) -> int:
    role = role.lower()
    if re.search(r"\bceo\b|chief executive", role):
        return 0
    return 1 if re.search(r"founder|\bpresident\b|\bchair", role) else 2


def pick_executives(officers: list[dict], speakers: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """The few (name, role) pairs worth searching for: top officers, CEO first, under
    the name they go by on air when a captured speaker shows it, then speakers the
    officer list lacks."""
    listed = [(clean_name(o["name"]), o.get("title") or "") for o in officers]
    listed = sorted(((n, r) for n, r in listed if n and is_executive_role(r)), key=lambda e: _role_rank(e[1]))
    spoken = [(clean_name(n), r) for n, r in speakers]
    spoken = [(n, r) for n, r in spoken if n]

    picked: list[tuple[str, str]] = []
    for name, role in listed + spoken:
        if any(same_person(name, p) for p, _ in picked):
            continue
        picked.append((next((s for s, _ in spoken if same_person(name, s)), name), role))
    return picked[:MAX_EXECUTIVES_PER_COMPANY]


async def refresh_executives(db: AsyncSession, stock: Stock, now: datetime) -> bool:
    """Bring a company's stored executives up to date if they are due. Returns whether
    a lookup was made. A failed lookup never removes anyone."""
    existing = (
        await db.execute(select(CompanyExecutive).where(CompanyExecutive.stock_id == stock.id))
    ).scalars().all()
    if existing and all(e.refreshed_at and now - e.refreshed_at < REFRESH_AFTER for e in existing):
        return False

    profile = await fetch_company_officers(stock.ticker)
    if profile is None and existing:
        return True
    if profile and profile["company_name"] and not stock.company_name:
        stock.company_name = profile["company_name"]

    speakers = (
        await db.execute(
            select(StockMention.speaker_name, StockMention.speaker_role)
            .where(
                StockMention.stock_id == stock.id,
                StockMention.is_executive_remark.is_(True),
                StockMention.speaker_name.is_not(None),
                StockMention.mentioned_at >= now - SPEAKER_LOOKBACK,
            )
            .order_by(StockMention.mentioned_at.desc())
        )
    ).all()
    picked = pick_executives(profile["officers"] if profile else [], [(n, r or "") for n, r in speakers])

    by_name = {e.name: e for e in existing}
    for name, role in picked:
        row = by_name.pop(name[:200], None)
        if row is None:
            row = CompanyExecutive(stock_id=stock.id, name=name[:200])
            db.add(row)
        row.role = role[:300] or None
        row.refreshed_at = now if profile else None
    for departed in by_name.values():
        await db.delete(departed)
    await db.commit()
    return True


# --- matching episodes ---------------------------------------------------------------

_ROLE = (
    r"(?:ceo|cfo|coo|cto|president|chair(?:man|woman|person)?|(?:co-?)?founder|chief|officer|executive|boss|guests?)"
)
_WORD = r"[\w&'-]+,?\s+"
# The name (marked as \x00), optionally introduced by a title: "NVIDIA founder and CEO Jensen Huang".
_PERSON = rf"(?:(?:{_WORD}){{0,8}}?{_ROLE},?\s+)?\x00"

_GUEST_ANYWHERE = re.compile(
    rf"\b(?:(?<!wrong )(?<!deal )(?<!problem )(?<!feud )(?<!fight )(?<!battle )(?<!trouble )with"
    rf"|featuring|feat\.?|ft\.?|joined by|welcomes?|interviews?|interviewing|guests?:?|guests? (?:is|are|include))\s+{_PERSON}"
    rf"|\x00(?:,[^.!?]{{0,80}},)?\s+(?:joins (?:us|me|the (?:show|podcast|pod|program))|sits down with|stops by"
    rf"|joins [^.!?]{{0,60}}\bto (?:discuss|talk)|is (?:our|my|today's|this week's) guest)"
)
_GUEST_TITLE = re.compile(
    rf"^(?:(?:ep(?:isode)?\.?\s*)?#?\d+\W+)?{_PERSON}\s*(?:$|[:|(\u2013\u2014]|-\s|,\s*(?:{_WORD}){{0,5}}?{_ROLE}\b)"
    rf"|(?:[|:\u2013\u2014]|\s-)\s*{_PERSON}\s*$"
)


def _company_words(stock: Stock) -> list[str]:
    key = company_key(stock.company_name)
    if not key:
        return []
    return [w for w in (key[0], _SPOKEN_COMPANY.get(key[0])) if w]


def search_term(executive_name: str, stock: Stock) -> str:
    """Company plus surname, so it finds the person whichever first name a show uses."""
    words = _company_words(stock)
    return f"{words[-1]} {executive_name.split()[-1]}" if words else executive_name


def _mark_name(text: str, executive_name: str) -> str:
    """Folded text with every mention of the executive replaced by a NUL marker."""
    first, last = executive_name.split()[0], re.escape(_fold(executive_name.split()[-1]))
    text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>|\x00", " ", _fold(text))).strip()
    return re.sub(
        rf"\b([a-z][\w'.-]*)(?: [a-z]\.?)? {last}\b(?!')",
        lambda m: "\x00" if _same_first_name(m.group(1), first) else m.group(0),
        text,
    )


def features_executive(episode: dict, executive_name: str, stock: Stock) -> bool:
    """Whether the episode's listing presents this executive as a guest. Shows discuss
    famous executives far more often than they host them, and every match costs a
    transcription, so anything unclear counts as no. The company must be mentioned
    too, which rules out namesakes."""
    title = _mark_name(episode["title"], executive_name)
    description = _mark_name(episode["description"], executive_name)
    if not (_GUEST_TITLE.search(title) or _GUEST_ANYWHERE.search(title) or _GUEST_ANYWHERE.search(description)):
        return False
    listing = " ".join((episode["title"], episode["description"], episode.get("show") or ""))
    if re.search(rf"\b{re.escape(stock.ticker)}\b", listing):
        return True
    return any(re.search(rf"\b{re.escape(w)}\b", _fold(listing)) for w in _company_words(stock))
