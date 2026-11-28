import re
import statistics


# Longest/more-specific platform names must be checked before their shorter
# parent names (for example, "Xbox Series X" before "Xbox").
PLATFORM_PATTERNS = [
    ("Nintendo 3DS", r"nintendo\s+3ds|\b3ds\b"),
    ("Nintendo DS", r"nintendo\s+ds|\bnds\b|\bds\b"),
    ("Game Boy Advance", r"game\s+boy\s+advance|\bgba\b"),
    ("Game Boy Color", r"game\s+boy\s+color|\bgbc\b"),
    ("Game Boy", r"game\s+boy|\bgb\b"),
    ("Nintendo Switch", r"nintendo\s+switch|\bswitch\b"),
    ("GameCube", r"game\s*cube|\bngc\b"),
    ("Nintendo 64", r"nintendo\s*64|\bn64\b"),
    ("SNES", r"super\s+nintendo|\bsnes\b"),
    ("NES", r"nintendo\s+entertainment\s+system|\bnes\b"),
    ("Wii U", r"wii\s*u"),
    ("Wii", r"\bwii\b"),
    ("PlayStation 5", r"playstation\s*5|\bps5\b"),
    ("PlayStation 4", r"playstation\s*4|\bps4\b"),
    ("PlayStation 3", r"playstation\s*3|\bps3\b"),
    ("PlayStation 2", r"playstation\s*2|\bps2\b"),
    ("PlayStation", r"playstation\s*1|\bps1\b|\bpsx\b"),
    ("PS Vita", r"playstation\s+vita|\bps\s*vita\b|\bpsvita\b"),
    ("PSP", r"playstation\s+portable|\bpsp\b"),
    ("Xbox Series X/S", r"xbox\s+series\s+[xs]|\bxbox\s+series\b"),
    ("Xbox One", r"\bxbox\s+one\b"),
    ("Xbox 360", r"\bxbox\s+360\b"),
    ("Xbox", r"\bxbox\b"),
]

# Only positively identified North American releases are eligible.
# ESRB is included as a practical North American release marker; unknown
# region titles are deliberately excluded to avoid international variants.
REGION_PATTERNS = [
    ("North American", r"\bntsc\s*[- ]?u\b|\busa\s+version\b|\bnorth\s+american\b|\bnorth\s+america\b|\b(us|usa)\s+release\b|\bna\s+version\b|\besrb\b"),
    ("NTSC-J", r"\bntsc\s*[- ]?j\b|\bjapanese\s+version\b|\bjapan\b|\bjapanese\b"),
    ("PAL", r"\bpal\b|\beuropean\s+version\b|\beurope\b|\buk\s+version\b"),
    ("UAE", r"\buae\b|\bunited\s+arab\s+emirates\b"),
    ("Australia", r"\baustralian\b|\baustralia\b"),
    ("Korea", r"\bkorean\b|\bkorea\b"),
    ("NTSC", r"\bntsc\b"),
]

CONDITION_PATTERNS = [
    ("sealed", r"\bfactory\s+sealed\b|\bsealed\b|\bbrand\s+new\b"),
    ("cib", r"\bcib\b|\bcomplete\s+in\s+(?:box|case)\b|\bcomplete\b|\bboxed\b"),
    ("loose", r"\bloose\b|\bcartridge\s+only\b|\bcart\s+only\b|\bdisc\s+only\b|\bgame\s+only\b"),
]

IGNORED_WORDS = {
    "the", "and", "for", "with", "from", "game", "video", "new", "used",
    "tested", "working", "complete", "edition", "authentic", "original",
    "version", " ntsc", "pal",
}


def _find_label(text, patterns):
    for label, pattern in patterns:
        if re.search(pattern, text, flags=re.IGNORECASE):
            return label
    return None


def _platform(title):
    return _find_label(title, PLATFORM_PATTERNS)


def _region(title):
    return _find_label(title, REGION_PATTERNS)


def _condition(title):
    return _find_label(title, CONDITION_PATTERNS) or "unknown"


def _game_tokens(title):
    text = title.lower()
    for _, pattern in PLATFORM_PATTERNS:
        text = re.sub(pattern, " ", text, flags=re.IGNORECASE)
    for _, pattern in REGION_PATTERNS:
        text = re.sub(pattern, " ", text, flags=re.IGNORECASE)
    for _, pattern in CONDITION_PATTERNS:
        text = re.sub(pattern, " ", text, flags=re.IGNORECASE)
    text = re.sub(r"\b(?:19|20)\d{2}\b", " ", text)
    words = re.findall(r"[a-z0-9]+", text)
    return {
        word for word in words
        if len(word) > 1 and word not in IGNORED_WORDS
    }


def _same_game(target_tokens, candidate_tokens):
    if not target_tokens or not candidate_tokens:
        return False

    # Sequel/volume numbers must match exactly: "Game 2" is not "Game".
    target_numbers = {word for word in target_tokens if word.isdigit()}
    candidate_numbers = {word for word in candidate_tokens if word.isdigit()}
    if target_numbers != candidate_numbers:
        return False

    overlap = len(target_tokens & candidate_tokens)
    # Require almost all of the shorter title to match, while allowing
    # harmless extra wording in one seller's title.
    return overlap / min(len(target_tokens), len(candidate_tokens)) >= 0.80


def estimate_value(item, candidates, minimum=3):
    """Estimate value only from listings matching platform, region and condition."""
    title = item.get("title", "")
    target_platform = _platform(title)
    target_region = _region(title)
    target_condition = _condition(title)
    target_game = _game_tokens(title)

    # Require positive North American identification. This excludes known
    # international regions and listings whose region is not stated.
    if target_region != "North American":
        return None, 0

    # Without a detectable platform/game identity, comparisons are too risky.
    if not target_platform or not target_game:
        return None, 0

    prices = []
    seen_ids = set()

    for candidate in candidates:
        candidate_id = candidate.get("itemId")
        if candidate_id == item.get("itemId") or candidate_id in seen_ids:
            continue

        candidate_title = candidate.get("title", "")
        if _platform(candidate_title) != target_platform:
            continue
        if _region(candidate_title) != "North American":
            continue
        if _condition(candidate_title) != target_condition:
            continue
        if not _same_game(target_game, _game_tokens(candidate_title)):
            continue

        try:
            price = float(candidate.get("price", {}).get("value"))
        except (TypeError, ValueError):
            continue
        if price <= 0:
            continue

        if candidate_id:
            seen_ids.add(candidate_id)
        prices.append(price)

    if len(prices) < minimum:
        return None, len(prices)
    return float(statistics.median(prices)), len(prices)
