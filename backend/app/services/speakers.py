"""Who made a remark: tidying the speaker the model extracted, and deciding whether it
is first-hand -- an executive talking about their own company -- rather than an anchor,
analyst or fund manager talking about someone else's."""
import re
from typing import Optional

_BLANKS = {"", "unknown", "unnamed", "unidentified", "not stated", "not specified", "n/a", "na", "none", "null"}
_MAX_CHARS = 120

_EXECUTIVE_ROLE_RE = re.compile(
    r"\bc[efot]o\b|\bchief\b.*\bofficer\b|\bchief executive\b"
    r"|(?<!vice )(?<!vice-)\bpresident\b|\bchair(man|woman|person)?\b|\b(co-?)?founder\b",
    re.IGNORECASE,
)
_PAST_ROLE_RE = re.compile(r"\b(former|formerly|ex|retired|previous|past)\b", re.IGNORECASE)

# Words that vary between ways of writing the same company's name.
_COMPANY_NOISE = {
    "the", "inc", "incorporated", "corp", "corporation", "co", "company", "ltd", "limited", "plc", "llc",
    "holdings", "holding", "group", "com", "platforms", "technology", "technologies", "sa", "nv", "ag", "se",
}


def _clean(value) -> Optional[str]:
    if not isinstance(value, str):
        return None
    text = re.sub(r"\s+", " ", value).strip()
    return None if text.lower() in _BLANKS else text[:_MAX_CHARS]


def clean_speaker(raw) -> Optional[dict]:
    """The model's speaker as {"name", "role", "company"}, or None when it identified
    neither a name nor a role (a company alone doesn't say who spoke)."""
    if not isinstance(raw, dict):
        return None
    speaker = {k: _clean(raw.get(k)) for k in ("name", "role", "company")}
    return speaker if speaker["name"] or speaker["role"] else None


def is_executive_role(role: Optional[str]) -> bool:
    """A current top executive, founder or chair. Vice presidents and former
    executives don't count."""
    return bool(role) and not _PAST_ROLE_RE.search(role) and bool(_EXECUTIVE_ROLE_RE.search(role))


def _company_key(name: Optional[str]) -> tuple[str, ...]:
    words = re.findall(r"[a-z0-9]+", (name or "").lower().replace("'", ""))
    return tuple(w for w in words if w not in _COMPANY_NOISE)


def same_company(a: Optional[str], b: Optional[str]) -> bool:
    """Whether two names are the same company, ignoring legal suffixes. Deliberately
    not a prefix match: "Apple" is not "Apple Hospitality"."""
    key = _company_key(a)
    return bool(key) and key == _company_key(b)


def is_executive_remark(speaker: Optional[dict], ticker: str, *company_names: Optional[str]) -> bool:
    """True when a named executive is speaking about their own company, known by its
    ticker or any of `company_names`. Unsure counts as False: a missed executive is
    scored like any other mention, while a wrong one would be over-weighted."""
    if not speaker or not speaker.get("name") or not is_executive_role(speaker.get("role")):
        return False
    company = speaker.get("company")
    if not company:
        return False
    return company.upper() == ticker.upper() or any(same_company(company, name) for name in company_names)


def speaker_payload(mention) -> Optional[dict]:
    """The speaker as the API returns it, from a StockMention or a row carrying its
    speaker columns. None when nobody was identified."""
    if not (mention.speaker_name or mention.speaker_role):
        return None
    return {
        "name": mention.speaker_name,
        "role": mention.speaker_role,
        "company": mention.speaker_company,
        "first_hand": bool(mention.is_executive_remark),
    }
