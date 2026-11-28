"""Small client for GamePriceFeed's public JSON API.

The API is free, requires no key, and asks consumers to credit the game's page.
"""
import json
import logging
import re
import time
from difflib import SequenceMatcher
from pathlib import Path
from urllib.parse import urlparse

import requests

LOG = logging.getLogger("awaddadeals.gamepricefeed")


class GamePriceFeedClient:
    BASE_URL = "https://gamepricefeed.com"
    CACHE_FILE = Path(__file__).resolve().parent.parent / "data" / "gamepricefeed_cache.json"
    CACHE_TTL = 24 * 60 * 60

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

    STOP_WORDS = {
        "nintendo", "sony", "microsoft", "sega", "game", "video", "the",
        "for", "with", "from", "new", "used", "authentic", "original",
        "tested", "working", "complete", "edition", "version", "ntsc", "usa",
        "us", "pal", "japan", "japanese", "loose", "boxed", "box", "cib",
        "sealed", "disc", "cartridge", "cart", "only", "w", "and",
    }

    def __init__(self, timeout=15):
        self.timeout = timeout
        self.session = requests.Session()
        self.cache = self._load_cache()
        self.search_cache = {}
        self.price_cache = {}

    def _load_cache(self):
        try:
            return json.loads(self.CACHE_FILE.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {"search": {}, "price": {}}

    def save_cache(self):
        self.CACHE_FILE.parent.mkdir(parents=True, exist_ok=True)
        self.CACHE_FILE.write_text(json.dumps(self.cache, indent=2), encoding="utf-8")

    @staticmethod
    def _key(text):
        return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()

    @classmethod
    def _family_from_title(cls, title):
        for pattern, family in cls.PLATFORM_PATTERNS:
            if re.search(pattern, title, flags=re.IGNORECASE):
                return family
        return None

    @classmethod
    def _tokens(cls, title):
        text = title.lower()
        for pattern, _ in cls.PLATFORM_PATTERNS:
            text = re.sub(pattern, " ", text, flags=re.IGNORECASE)
        text = re.sub(r"\b(?:19|20)\d{2}\b", " ", text)
        text = re.sub(r"\b(?:ntsc\s*[- ]?u|ntsc\s*[- ]?j|usa|u\.s\.|pal|japan|japanese|esrb|european)\b", " ", text)
        text = re.sub(r"\b(?:factory\s+sealed|sealed|complete\s+in\s+(?:box|case)|cib|boxed|loose|cartridge\s+only|cart\s+only|disc\s+only|game\s+only)\b", " ", text)
        words = re.findall(r"[a-z0-9]+", text)
        return {w for w in words if len(w) > 1 and w not in cls.STOP_WORDS}

    @classmethod
    def _region(cls, title):
        t = title.lower()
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
        t = title.lower()
        if re.search(r"\b(factory\s+sealed|sealed|brand\s+new)\b", t):
            return "sealed"
        if re.search(r"\b(cib|complete in (box|case)|boxed|complete)\b", t):
            return "cib"
        if re.search(r"\b(loose|cartridge only|cart only|disc only|game only)\b", t):
            return "loose"
        # A bare game listing is valued as loose, never as boxed or sealed.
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
        # Some search responses return one result object directly.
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
        cache_key = family + ":" + self._key(query)
        cached = self.cache.get("search", {}).get(cache_key)
        if cached and time.time() - cached.get("saved_at", 0) < 30 * 24 * 60 * 60:
            return cached.get("game")

        response = self.session.get(
            self.BASE_URL + "/api/search",
            params={"q": query},
            timeout=self.timeout,
        )
        response.raise_for_status()
        candidates = self._candidate_list(response.json())
        ranked = []
        for raw in candidates:
            candidate = self._candidate_identity(raw)
            if not candidate or candidate["family"] != family:
                continue
            candidate_tokens = self._tokens(candidate["name"])
            if not candidate_tokens:
                continue
            overlap = len(query_tokens & candidate_tokens)
            token_score = overlap / max(len(query_tokens), len(candidate_tokens))
            text_score = SequenceMatcher(
                None, self._key(" ".join(sorted(query_tokens))),
                self._key(" ".join(sorted(candidate_tokens)))
            ).ratio()
            score = max(token_score, text_score)
            ranked.append((score, candidate))
        ranked.sort(key=lambda pair: pair[0], reverse=True)
        game = ranked[0][1] if ranked and ranked[0][0] >= 0.72 else None
        self.cache.setdefault("search", {})[cache_key] = {
            "saved_at": time.time(), "game": game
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
        self.cache.setdefault("price", {})[cache_key] = {
            "saved_at": time.time(), "payload": payload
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
            return None
        payload = self.get_price(game["family"], game["slug"])
        if payload.get("release_status") == "cancelled":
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
            "game": payload.get("game") or game["name"],
            "family": game["family"],
            "slug": game["slug"],
            "region": region,
            "condition": condition,
            "link": link,
            "credit_text": credit.get("text") or "Price from gamepricefeed",
            "terms": credit.get("terms") or self.BASE_URL + "/use-our-prices",
        }
