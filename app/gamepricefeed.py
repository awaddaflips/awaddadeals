"""Small client for GamePriceFeed's public JSON API.

The API is free, requires no key, and asks consumers to credit the game's page.
"""
import json
import logging
import re
import time
from pathlib import Path
from urllib.parse import urlparse

import requests

LOG = logging.getLogger("awaddadeals.gamepricefeed")


class GamePriceFeedClient:
    BASE_URL = "https://gamepricefeed.com"
    CACHE_FILE = Path(__file__).resolve().parent.parent / "data" / "gamepricefeed_cache.json"
    CACHE_TTL = 24 * 60 * 60
    SEARCH_CACHE_TTL = 30 * 24 * 60 * 60
    MATCH_VERSION = "strict-v3"

    PLATFORM_FAMILIES = {
        "Nintendo Entertainment System": "nes", "NES": "nes",
        "Super Nintendo": "snes", "SNES": "snes",
        "Nintendo 64": "n64", "N64": "n64",
        "GameCube": "gc", "Nintendo GameCube": "gc",
        "Game Boy": "gb", "Game Boy Color": "gbc",
        "Game Boy Advance": "gba", "Nintendo DS": "nds", "DS": "nds",
        "Nintendo 3DS": "3ds", "3DS": "3ds",
        "Wii": "wii", "Wii U": "wiiu", "Nintendo Switch": "switch",
        "Switch": "switch",
        "Mega Drive": "md", "Sega Genesis": "md",
        "Master System": "sms", "Game Gear": "gg",
        "Sega Saturn": "saturn", "Dreamcast": "dc",
        "PlayStation": "ps1", "PlayStation 1": "ps1", "PS1": "ps1",
        "PlayStation 2": "ps2", "PS2": "ps2",
        "PlayStation 3": "ps3", "PS3": "ps3",
        "PlayStation Portable": "psp", "PSP": "psp",
        "PlayStation Vita": "vita", "PS Vita": "vita",
        "Xbox": "xbox", "Xbox 360": "x360",
    }

    PLATFORM_PATTERNS = [
        (r"\bnintendo\s+entertainment\s+system\b|\bnes\b", "nes"),
        (r"\bsuper\s+nintendo\b|\bsnes\b", "snes"),
        (r"\bnintendo\s*64\b|\bn64\b", "n64"),
        (r"\bgame\s*cube\b|\bgamecube\b", "gc"),
        (r"\bgame\s+boy\s+advance\b|\bgba\b", "gba"),
        (r"\bgame\s+boy\s+color\b|\bgbc\b", "gbc"),
        (r"\bgame\s+boy\b|\bgameboy\b", "gb"),
        (r"\bnintendo\s+3ds\b|\b3ds\b", "3ds"),
        (r"\bwii\s*u\b", "wiiu"),
        (r"\bwii\b", "wii"),
        (r"\bnintendo\s+switch\b|\bswitch\b", "switch"),
        (r"\bnintendo\s+ds\b|\bnds\b", "nds"),
        (r"\bplaystation\s+portable\b|\bpsp\b", "psp"),
        (r"\bplaystation\s+vita\b|\bps\s*vita\b|\bpsvita\b", "vita"),
        (r"\bplaystation\s*[45]\b|\bps[45]\b", "unsupported"),
        (r"\bplaystation\s*3\b|\bps3\b", "ps3"),
        (r"\bplaystation\s*2\b|\bps2\b", "ps2"),
        (r"\bplaystation\s*1\b|\bps1\b|\bpsx\b|\bplaystation\b", "ps1"),
        (r"\bxbox\s+360\b", "x360"),
        (r"\bxbox\s+(?:one|series\s+[xs])\b", "unsupported"),
        (r"\bxbox\b", "xbox"),
        (r"\bsega\s+genesis\b|\bmega\s+drive\b", "md"),
        (r"\bmaster\s+system\b", "sms"),
        (r"\bgame\s+gear\b", "gg"),
        (r"\bsega\s+saturn\b", "saturn"),
        (r"\bdreamcast\b", "dc"),
    ]

    # Only generic listing/condition words belong here. Keep words such as
    # "new", "edition", "original", "game", and sequel numbers because
    # they can distinguish one actual game title from another.
    STOP_WORDS = {
        "sony", "microsoft", "nintendo", "sega", "tested", "working",
        "complete", "ntsc", "usa", "us", "pal", "japan", "japanese",
        "loose", "boxed", "box", "cib", "sealed", "disc", "cartridge",
        "cart", "only", "w", "with", "the", "for", "from",
    }

    def __init__(self, timeout=15):
        self.timeout = timeout
        self.session = requests.Session()
        self.cache = self._load_cache()
        self.search_cache = {}
        self.price_cache = {}

    def _load_cache(self):
        try:
            data = json.loads(self.CACHE_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("search", {})
                data.setdefault("price", {})
                return data
        except (OSError, json.JSONDecodeError):
            pass
        return {"search": {}, "price": {}}

    def save_cache(self):
        self.CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        self.CACHE_FILE.write_text(json.dumps(self.cache, indent=2), encoding="utf-8")

    @staticmethod
    def _key(text):
        return re.sub(r"[^a-z0-9]+", " ", str(text).lower()).strip()

    @classmethod
    def _family_from_title(cls, title):
        for pattern, family in cls.PLATFORM_PATTERNS:
            if re.search(pattern, str(title), flags=re.IGNORECASE):
                return family
        return None

    @classmethod
    def _tokens(cls, title):
        """Extract meaningful game-title tokens from a noisy listing title."""
        text = str(title).lower()

        # Remove console names/codes and listing metadata before comparing.
        for pattern, _ in cls.PLATFORM_PATTERNS:
            text = re.sub(pattern, " ", text, flags=re.IGNORECASE)
        text = re.sub(r"\b(?:19|20)\d{2}\b", " ", text)
        text = re.sub(
            r"\b(?:ntsc\s*[- ]?u|ntsc\s*[- ]?j|usa|u\.s\.|pal|japan|japanese|esrb|european)\b",
            " ", text,
        )
        text = re.sub(
            r"\b(?:factory\s+sealed|sealed|complete\s+in\s+(?:box|case)|cib|boxed|loose|"
            r"cartridge\s+only|cart\s+only|disc\s+only|game\s+only)\b",
            " ", text,
        )

        # Strip common accessory/condition descriptions when they are
        # presented as listing extras (e.g. "w/ Manual & Tested").
        text = re.sub(
            r"\b(?:w|with|includes?|including|comes\s+with)\s*/?\s*"
            r"(?:the\s+)?(?:manual|instructions|instruction\s+booklet|booklet)\b",
            " ", text,
        )
        text = re.sub(
            r"\b(?:manual|instructions|instruction\s+booklet|booklet)\s+(?:included|in\s+box)\b",
            " ", text,
        )
        text = re.sub(r"\b(?:brand\s+new|new\s+condition|very\s+good|good\s+condition)\b", " ", text)

        words = re.findall(r"[a-z0-9]+", text)
        return {word for word in words if len(word) > 1 and word not in cls.STOP_WORDS}

    @classmethod
    def _same_game_title(cls, first, second):
        """Require the same meaningful title tokens; no fuzzy title matches."""
        first_tokens = cls._tokens(first)
        second_tokens = cls._tokens(second)
        return bool(first_tokens) and first_tokens == second_tokens

    @classmethod
    def _region(cls, title):
        t = str(title).lower()
        if re.search(r"\b(ntsc\s*[- ]?j|japan|japanese)\b", t):
            return "ntscj"
        if re.search(r"\b(pal|europe|european|uk version|australian)\b", t):
            return "pal"
        if re.search(r"\b(ntsc\s*[- ]?u|usa version|us version|north american|esrb)\b", t):
            return "ntsc"
        # eBay US is the marketplace; explicitly marked imports are not
        # blended into NTSC-U, while unmarked listings default to US.
        if re.search(r"\b(uae|united arab emirates|korea|korean|china|chinese|asia|import|region free pal)\b", t):
            return None
        return "ntsc"

    @classmethod
    def _condition(cls, title):
        t = str(title).lower()
        if re.search(r"\b(factory\s+sealed|sealed|brand\s+new)\b", t):
            return "sealed"
        if re.search(r"\b(cib|complete in (box|case)|boxed|complete)\b", t):
            return "cib"
        if re.search(r"\b(loose|cartridge only|cart only|disc only|game only)\b", t):
            return "loose"
        return "loose"

    @staticmethod
    def _candidate_list(payload):
        if isinstance(payload, list):
            return payload
        if not isinstance(payload, dict):
            return []
        for key in ("games", "results", "matches", "items", "data"):
            value = payload.get(key)
            if isinstance(value, list):
                return value
            if isinstance(value, dict):
                nested = GamePriceFeedClient._candidate_list(value)
                if nested:
                    return nested
        if payload.get("slug") or payload.get("game_id"):
            return [payload]
        return []

    @classmethod
    def _candidate_identity(cls, candidate):
        if not isinstance(candidate, dict):
            return None
        game_id = candidate.get("game_id") or candidate.get("id") or ""
        family = candidate.get("family") or candidate.get("platform_id") or candidate.get("console_id")
        console = candidate.get("console") or candidate.get("platform")
        if not family and isinstance(console, str):
            family = cls.PLATFORM_FAMILIES.get(console)
            if not family:
                family = cls._family_from_title(console)
        if isinstance(family, str) and family.lower() not in set(cls.PLATFORM_FAMILIES.values()):
            family = cls.PLATFORM_FAMILIES.get(family) or cls._family_from_title(family)
        slug = candidate.get("slug")
        page = candidate.get("url") or candidate.get("page") or candidate.get("page_url") or candidate.get("address")
        if isinstance(page, str):
            path = urlparse(page).path.strip("/").split("/")
            if len(path) >= 3 and path[0] == "game":
                family = family or path[1]
                slug = slug or path[2]
        if isinstance(game_id, str) and ":" in game_id:
            id_family, id_slug = game_id.split(":", 1)
            family = family or id_family
            slug = slug or id_slug
        name = candidate.get("game") or candidate.get("name") or candidate.get("title")
        if not family or not slug or not name:
            return None
        return {"family": str(family).lower(), "slug": str(slug), "name": str(name)}

    def search_game(self, title, family):
        query_tokens = self._tokens(title)
        if not query_tokens or not family:
            return None

        query = " ".join(sorted(query_tokens))
        cache_key = f"{self.MATCH_VERSION}:{family}:{self._key(query)}"
        cached = self.cache.get("search", {}).get(cache_key)
        if cached and time.time() - cached.get("saved_at", 0) < self.SEARCH_CACHE_TTL:
            cached_game = cached.get("game")
            if (
                cached_game
                and cached_game.get("family") == family
                and self._same_game_title(title, cached_game.get("name", ""))
            ):
                return cached_game
            if cached_game is None:
                return None

        response = self.session.get(
            self.BASE_URL + "/api/search",
            params={"q": query},
            timeout=self.timeout,
        )
        response.raise_for_status()
        candidates = self._candidate_list(response.json())
        matches = {}

        for raw in candidates:
            candidate = self._candidate_identity(raw)
            if not candidate or candidate["family"] != family:
                continue
            if not self._same_game_title(title, candidate["name"]):
                continue
            matches[candidate["slug"]] = candidate

        # If multiple distinct API records normalize to the same title,
        # don't guess which record should supply the price.
        game = next(iter(matches.values())) if len(matches) == 1 else None
        self.cache.setdefault("search", {})[cache_key] = {
            "saved_at": time.time(),
            "game": game,
        }
        return game

    def get_price(self, family, slug):
        cache_key = family + ":" + slug
        cached = self.cache.get("price", {}).get(cache_key)
        if cached and time.time() - cached.get("saved_at", 0) < self.CACHE_TTL:
            return cached.get("payload")

        response = self.session.get(
            self.BASE_URL + "/api/price",
            params={"family": family, "slug": slug},
            timeout=self.timeout,
        )
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, dict):
            return {}
        self.cache.setdefault("price", {})[cache_key] = {
            "saved_at": time.time(),
            "payload": payload,
        }
        return payload

    def quote_for_listing(self, title, minimum_sales=5):
        """Return a conservative GamePriceFeed quote, or None if not safely matchable."""
        family = self._family_from_title(title)
        if family == "unsupported":
            return None
        region = self._region(title)
        condition = self._condition(title)
        if not family or not region or not condition:
            return None

        game = self.search_game(title, family)
        if not game:
            LOG.info("No exact GamePriceFeed title match for listing: %r", title)
            return None

        payload = self.get_price(game["family"], game["slug"])
        if not payload or payload.get("release_status") == "cancelled":
            return None

        # Independently verify the title returned by the price endpoint.
        api_game_name = payload.get("game") or payload.get("name") or game["name"]
        if not self._same_game_title(title, api_game_name):
            LOG.warning(
                "Rejected GamePriceFeed title mismatch: listing=%r, search=%r, pricing=%r",
                title, game["name"], api_game_name,
            )
            return None

        # If the price endpoint supplies a platform identifier, verify it too.
        api_family = payload.get("family") or payload.get("platform_id")
        if api_family:
            normalized_family = str(api_family).lower()
            if normalized_family not in set(self.PLATFORM_FAMILIES.values()):
                normalized_family = self.PLATFORM_FAMILIES.get(api_family) or self._family_from_title(api_family)
            if normalized_family and normalized_family != family:
                LOG.warning(
                    "Rejected GamePriceFeed platform mismatch: listing_family=%s, price_family=%s",
                    family, api_family,
                )
                return None

        price_data = (
            payload.get("prices_by_region", {})
            .get(region, {})
            .get(condition, {})
        )
        try:
            median = float(price_data["median"])
            sales = int(price_data["n"])
        except (KeyError, TypeError, ValueError):
            return None

        confidence = str(price_data.get("confidence", "")).lower()
        if median <= 0 or sales < minimum_sales or confidence not in ("good", "high"):
            return None

        credit = payload.get("credit") or {}
        link = credit.get("link") or (
            self.BASE_URL + "/game/" + game["family"] + "/" + game["slug"]
        )
        return {
            "value": median,
            "count": sales,
            "confidence": confidence,
            "source": "GamePriceFeed sold-price estimate",
            "game": api_game_name,
            "family": game["family"],
            "slug": game["slug"],
            "region": region,
            "condition": condition,
            "link": link,
            "credit_text": credit.get("text") or "Price from gamepricefeed",
            "terms": credit.get("terms") or self.BASE_URL + "/use-our-prices",
        }

