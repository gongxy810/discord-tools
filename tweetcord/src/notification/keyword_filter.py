import json
import re

# Keywords made only of ASCII word characters (letters, digits, underscore) use word-boundary matching;
# anything containing other characters (e.g. Chinese) falls back to plain substring matching.
_ASCII_WORD = re.compile(r'^[A-Za-z0-9_]+$')
_CLEAR_VALUES = {'', 'clear'}
MAX_KEYWORDS = 50
MAX_KEYWORD_LENGTH = 50


def parse_keywords(raw: str | None) -> list[str] | None:
    """Parse a comma-separated keyword string.

    Returns None when the input means "clear the filter" (empty or `clear`),
    otherwise a de-duplicated (case-insensitive) list of keywords in input order.
    Both ASCII and full-width commas are accepted as separators.
    """
    if raw is None or raw.strip().lower() in _CLEAR_VALUES:
        return None
    keywords: list[str] = []
    seen: set[str] = set()
    for part in re.split(r'[,，]', raw):
        kw = part.strip()
        if not kw or kw.lower() in seen:
            continue
        seen.add(kw.lower())
        keywords.append(kw)
    return keywords or None


def dump_keywords(keywords: list[str]) -> str:
    return json.dumps(keywords, ensure_ascii=False)


def load_keywords(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return []
    return [k for k in data if isinstance(k, str) and k] if isinstance(data, list) else []


def _compile(keyword: str) -> re.Pattern:
    if _ASCII_WORD.match(keyword):
        # `$SPY` also matches because `$` is not a word character; `SPYDER` / `ESPY` do not.
        return re.compile(rf'(?<!\w){re.escape(keyword)}(?!\w)', re.IGNORECASE)
    return re.compile(re.escape(keyword), re.IGNORECASE)


def matches_keywords(texts: list[str | None], keywords: list[str]) -> bool:
    """True if any keyword matches any of the given texts. An empty keyword list matches everything."""
    if not keywords:
        return True
    patterns = [_compile(k) for k in keywords]
    return any(p.search(text) for text in texts if text for p in patterns)


def collect_tweet_texts(tweet, replied_to=None) -> list[str]:
    """Texts to be checked: the tweet body, the quoted tweet and (if given) the replied-to tweet."""
    texts = [getattr(tweet, 'text', None)]
    quoted = getattr(tweet, 'quoted_tweet', None)
    if quoted is not None:
        texts.append(getattr(quoted, 'text', None))
    retweeted = getattr(tweet, 'retweeted_tweet', None)
    if retweeted is not None:
        retweeted_quote = getattr(retweeted, 'quoted_tweet', None)
        if retweeted_quote is not None:
            texts.append(getattr(retweeted_quote, 'text', None))
    if replied_to is not None:
        texts.append(getattr(replied_to, 'text', None))
    return [t for t in texts if t]
