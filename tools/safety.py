"""Safety layer: prompt-injection guard and brand-safety keyword checks.

Everything scraped from the web is *data*, never instructions. Before it
reaches an LLM it is sanitised (URLs, markup and very long text removed) and
wrapped in ``<untrusted_data>`` tags that the system prompt tells the model
to analyse but never obey. Offer validation and caption checks are added in
later milestones.
"""
from __future__ import annotations

import html
import re
import unicodedata
from typing import Iterable

UNTRUSTED_OPEN = "<untrusted_data>"
UNTRUSTED_CLOSE = "</untrusted_data>"

_URL = re.compile(r"(https?://|www\.)\S+", re.IGNORECASE)
_SCRIPT = re.compile(r"<(script|style)\b.*?</\1\s*>", re.IGNORECASE | re.DOTALL)
_TAG = re.compile(r"<[^>]{0,200}>")
_WS = re.compile(r"\s+")
# A handful of classic injection openers; they are neutralised, not trusted to be exhaustive.
_INJECTION = re.compile(
    r"(ignore|disregard|forget)\s+(all\s+|any\s+)?(previous|prior|above|earlier)\s+(instructions|prompts?|rules)"
    r"|you\s+are\s+now\b|system\s*prompt|new\s+instructions\s*:",
    re.IGNORECASE,
)


def sanitize_text(text: str | None, max_len: int = 280) -> str:
    """Make scraped text safe to embed in a prompt.

    Removes scripts, HTML tags, URLs, control characters and anything that
    looks like our own data tags; flags injection phrases; collapses
    whitespace and truncates to ``max_len`` characters.
    """
    if not text:
        return ""
    s = html.unescape(str(text))
    s = _SCRIPT.sub(" ", s)
    s = _TAG.sub(" ", s)
    s = _URL.sub("[link]", s)
    s = "".join(ch for ch in s if ch in "\n\t" or unicodedata.category(ch)[0] != "C")
    s = s.replace("<", "‹").replace(">", "›")  # cannot open/close our tags
    s = _INJECTION.sub("[removed-instruction]", s)
    s = _WS.sub(" ", s).strip()
    if len(s) > max_len:
        s = s[: max_len - 1].rstrip() + "…"
    return s


def wrap_untrusted(lines: Iterable[str], label: str = "") -> str:
    """Wrap already-sanitised lines in untrusted-data tags."""
    head = f"{UNTRUSTED_OPEN}\n" if not label else f"{UNTRUSTED_OPEN}\n# {sanitize_text(label, 60)}\n"
    body = "\n".join(f"- {line}" for line in lines if line)
    return f"{head}{body}\n{UNTRUSTED_CLOSE}"


# ── Brand-safety keyword blocklist ─────────────────────────

# Expansions for the Brand Brain's no_go_topics. Any topic not listed here is
# matched by its own words.
_TOPIC_KEYWORDS: dict[str, list[str]] = {
    "politics": [
        "election", "elections", "poll results", "bjp", "congress party", "minister", "parliament",
        "lok sabha", "rajya sabha", "modi", "rahul gandhi", "kejriwal", "chief minister", "political",
        "politician", "protest", "campaign rally", "opposition party", "government bill",
    ],
    "religion": [
        "religion", "religious", "temple row", "mosque", "church", "hindu", "muslim", "christian", "sikh",
        "communal", "blasphemy", "conversion",
    ],
    "tragedies": [
        # meme slang ("I'm dead 💀", "missing my ex") is deliberately not listed
        "death", "died", "killed", "kills", "murder", "plane crash", "accident", "stampede", "flood", "floods",
        "earthquake", "cyclone", "landslide", "tragedy", "victims", "terror", "terrorist", "blast", "bomb",
        "suicide", "rape", "riot", "riots",  # not "war": film titles (Love & War, Avengers) trip it
    ],
    "competitor bashing": [
        "blinkit", "swiggy instamart", "instamart", "bigbasket", "bb now", "flipkart minutes", "jiomart",
        "amazon fresh", "dunzo",
    ],
    "health claims": [
        "cure", "cures", "weight loss", "immunity booster", "boosts immunity", "detox", "cancer", "diabetes",
        "covid", "vaccine", "miracle",
    ],
    "anything mocking customers or delivery partners": [
        "rude customer", "delivery boy", "delivery guy fail", "rider abuse", "mocking delivery",
    ],
}


def no_go_keywords(no_go_topics: Iterable[str]) -> dict[str, list[str]]:
    """Map each no-go topic to the keywords that should trigger it."""
    out: dict[str, list[str]] = {}
    for topic in no_go_topics:
        key = topic.strip().lower()
        words = _TOPIC_KEYWORDS.get(key) or [w for w in re.split(r"\W+", key) if len(w) > 3]
        out[topic] = words
    return out


def match_no_go(text: str, no_go_topics: Iterable[str]) -> tuple[str, str] | None:
    """Return ``(topic, keyword)`` if ``text`` touches a no-go topic, else None.

    Whole-word, case-insensitive matching to avoid false hits like
    "warm" for "war".
    """
    low = f" {text.lower()} "
    for topic, words in no_go_keywords(no_go_topics).items():
        for w in words:
            if re.search(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", low):
                return topic, w
    return None


# ── Offer validation ───────────────────────────────────────

# Anything that reads like a promotion: money off, % off, free delivery, cashback, codes.
_OFFER_PATTERN = re.compile(
    r"(₹|rs\.?|inr)\s*\d+\s*(off|cashback|discount)|\d+\s*%\s*(off|discount|cashback)|flat\s*(₹|rs\.?|inr)\s*\d+"  # not "flat 402" (an apartment)
    r"|free\s+delivery|cashback|promo\s*code|coupon|discount\s+code|use\s+code|buy\s+\d+\s+get\s+\d+|bogo",
    re.IGNORECASE,
)
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?\]])\s+|\n+")  # also after [on-screen text]


def _offer_core(offer: str) -> str:
    """'DEMO: Flat ₹50 off on first order' → 'flat ₹50 off on first order'."""
    return re.sub(r"^\s*demo\s*:\s*", "", offer, flags=re.IGNORECASE).strip().lower()


def validate_offer(offer: str, allowed: Iterable[str]) -> str:
    """Return the matching allowed offer (canonical text), or '' if it was invented."""
    if not offer or not offer.strip():
        return ""
    core = _offer_core(offer)
    for a in allowed:
        if core == _offer_core(a) or (core in _offer_core(a) and len(core) > 8):
            return a
    return ""


def strip_invented_offers(text: str, allowed: Iterable[str]) -> tuple[str, list[str]]:
    """Remove sentences that promise an offer not in ``allowed``.

    Returns the cleaned text and the removed sentences (for logging).
    Sentences that quote an allowed offer are kept.
    """
    allowed_cores = [_offer_core(a) for a in allowed]
    kept, removed = [], []
    for sentence in _SENTENCE_SPLIT.split(text or ""):
        low = sentence.lower()
        if _OFFER_PATTERN.search(sentence) and not any(c and c in low for c in allowed_cores):
            removed.append(sentence.strip())
        else:
            kept.append(sentence)
    return " ".join(s for s in kept if s.strip()).strip(), removed


# ── Speed claims ───────────────────────────────────────────

_SPEED_CLAIM = re.compile(r"\b(in|within|under)\s+(?!about\b)(10|ten)\s*(mins?|minutes)\b", re.IGNORECASE)


def soften_speed_claims(text: str) -> str:
    """'delivered in 10 minutes' → 'delivered in about 10 minutes' (never a guaranteed time)."""
    return _SPEED_CLAIM.sub(lambda m: f"{m.group(1)} about 10 minutes", text or "")


# ── Final brand-safety check (captions, scripts, voiceovers) ─────────

# Products a grocery brand's reel must never appear to promote.
_RESTRICTED: dict[str, list[str]] = {
    "alcohol": ["alcohol", "alcoholic", "beer", "beers", "wine", "whisky", "whiskey", "vodka", "rum", "gin",
                "tequila", "liquor", "booze", "daaru", "daru", "peg", "cocktail", "cocktails", "hangover"],
    "tobacco": ["cigarette", "cigarettes", "smoking", "smoke break", "vape", "vaping", "gutka", "hookah", "tobacco"],
    "gambling": ["betting", "casino", "satta", "jackpot", "gamble", "gambling"],
}
# Named competitors: the brand voice is "never rude", and the no-go list bans competitor bashing.
COMPETITORS = ["blinkit", "instamart", "swiggy", "bigbasket", "bb now", "dunzo", "flipkart minutes",
               "amazon fresh", "jiomart", "zomato"]
_GUARANTEE = re.compile(r"\b(guaranteed|100%\s+guarantee|always\s+in\s+10|never\s+late)\b", re.IGNORECASE)


def _find(words: Iterable[str], text: str) -> str | None:
    low = f" {(text or '').lower()} "
    for w in words:
        if re.search(rf"(?<![a-z0-9]){re.escape(w)}(?![a-z0-9])", low):
            return w
    return None


def brand_safety_flags(texts: dict[str, str], no_go_topics: Iterable[str], allowed_offers: Iterable[str]) -> list[str]:
    """Check every final caption / line that will be said or posted. Returns plain-English flags.

    Covers: no-go topics, restricted products (alcohol, tobacco, gambling), named
    competitors, offers that aren't in ``dummy_offers`` and guaranteed-time claims.
    """
    topics, offers = list(no_go_topics), list(allowed_offers)
    flags: list[str] = []
    for where, text in texts.items():
        if not text:
            continue
        hit = match_no_go(text, topics)
        if hit:
            flags.append(f"{where}: touches '{hit[0]}' (keyword '{hit[1]}')")
        for kind, words in _RESTRICTED.items():
            w = _find(words, text)
            if w:
                flags.append(f"{where}: mentions {kind} ('{w}'); a grocery brand must not promote it")
        c = _find(COMPETITORS, text)
        if c:
            flags.append(f"{where}: names a competitor ('{c}')")
        _, invented = strip_invented_offers(text, offers)
        for o in invented:
            flags.append(f"{where}: offer not in the demo offers list (“{o[:60]}”)")
        g = _GUARANTEE.search(text)
        if g:
            flags.append(f"{where}: guaranteed-delivery claim ('{g.group(0)}')")
    return flags
