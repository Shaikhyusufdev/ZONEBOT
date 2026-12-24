"""Filename and Telegram media metadata extraction."""

import os
import re
import unicodedata
from dataclasses import dataclass
from typing import Optional

from services.query_parser import FORMAT_ALIASES, LANGUAGE_ALIASES, QUALITY_ALIASES
from services.title_normalizer import normalize_title

RELEASE_TYPES = ("WEB-DL", "WEBRip", "BluRay", "HDRip", "DVDRip", "HDTV", "CAM", "PreDVD")

# Theatre-print tags: the tag and everything after it is junk, not part of the title.
_PRINT_TAG = re.compile(r"\b(?:hd[\s-]?tc|hd[\s-]?ts|hd[\s-]?cam|cam[\s-]?rip|pre[\s-]?dvd(?:[\s-]?rip)?|telesync)\b", re.IGNORECASE)
# Site / group / channel names, removed wherever they appear. Words may be joined by
# space, ".", "_" or "-". Naya naam mile to is list me jodo.
_SITES = (
    "cine vood", "hd hub 4 u", "hd hub", "av movies world", "vega movies", "filmy zilla", "filmy wap",
    "filmy fly", "movie rulz", "tamil rockers", "tamil blasters", "1 tamil mv", "tamil mv", "mp4 moviez",
    "movies flix", "movies mod", "movies verse", "movies 4 u", "kat movie hd", "sky movies hd", "9x movies",
    "extra movies", "uhd movies", "world free 4 u", "bolly 4 u", "download hub", "hd movie 2", "mlsbd",
    "toon world 4 all", "nuna drama", "mix channel",
)
# Telegram channels: removed only when written with "@".
_HANDLES = (
    "netflix villa original", "clipmatezone", "highway100bittu", "filmone movies", "mixchannel id", "filmfeve",
    "moviestudioabhi", "otthdflix", "maporiginals", "akdramahub", "latest movies 1stonnet", "primeroom",
    "jesseverse", "the silent teams", "princevegeta786", "bhmd4u", "cinemaa boxoffice", "unratedhd",
    "shirohige anime academy", "bobfiles", "runningmovieshd", "moviesworld738", "zinkmovies", "intermedia",
    "alpacinodump", "twg arena", "adrama lovers", "movies hub alpha official", "red eye network 01",
    "moviezzclub", "katupdate", "askoreandrama", "amzonmovies", "nanthakps", "theprofffesorr", "toxicmovie12", "supplygang30",
    "anime fair", "bt movies hd", "filmsclub04", "clipmatemovies", "king tv ofcc", "bob files1", "bobfiles", "team sarkar", "the 4x team", "nrdramaa",
)
_SEP = r"[\s._-]*"


def _names(names) -> str:
    return "|".join(_SEP.join(map(re.escape, n.split())) for n in sorted(names, key=len, reverse=True))


_TLD = r"(?:com|net|org|ms|ws|vip|lol|nl|cc|pw|bid|foo|bio|rent|cafe)"
# [..] (..) {..} groups that advertise a channel or website are dropped completely.
_JUNK_BRACKET = re.compile(
    r"[\[({][^\[\](){}]*(?:@|www[._ ]|telegram|anime[._ ]time|" + _names(_SITES) + r")[^\[\](){}]*[\])}]",
    re.IGNORECASE,
)
_SITE_NAMES = re.compile(
    r"(?<![A-Za-z0-9])(?:"
    r"@?(?:www[._ ]+)?(?:" + _names(_SITES) + r")(?:[._ ]+" + _TLD + r")?"
    r")(?![A-Za-z0-9])",
    re.IGNORECASE,
)
# Any "www name xyz" address, whatever the ending.
_WEB_ADDRESS = re.compile(r"(?<![A-Za-z0-9])www[._ ]+(?:limited[._ -]*edition|[A-Za-z0-9-]+)[._ ]+[A-Za-z]{2,6}(?![A-Za-z0-9])", re.IGNORECASE)
# Known channels need no gap after them: "@Netflix_Villa_OriginalKaala Paani".
_KNOWN_HANDLE = re.compile(r"@(?:" + _names(_HANDLES) + r")_?", re.IGNORECASE)
# "Join Us @channel" style adverts and the "TG :" label in front of a channel.
_JOIN_AD = re.compile(r"(?:❣️?[\s_]*)?(?<![A-Za-z])(?:join(?:[\s_]+us)?|TG|telegram)[\s_:~-]*(?=[\[({]?\s*@)", re.IGNORECASE)
# Any other "@channel" is removed too: up to the next gap, or (when "_" joins it to the
# movie name) the first word plus following channel-like words.
_NEW_HANDLE = re.compile(
    r"@(?:(?![A-Za-z0-9_]*(?:19|20)\d\d)[A-Za-z0-9_]+(?=[\s\]\[)(}{]|$)"
    r"|[A-Za-z0-9]+(?:_(?:movies?|moviez|hd|official|team|hub|files?|tv|original|zone|club|links?|world|cinema|prime|ofcc)(?![A-Za-z]))*_?)",
    re.IGNORECASE,
)


def _strip_junk(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)  # fancy letters like 𝚃𝙶 -> TG
    # emoji and flags (❤️ 🇮🇳 ❣️)
    text = "".join(" " if unicodedata.category(c) == "So" or c == "\ufe0f" else c for c in text)
    for pattern in (_JOIN_AD, _JUNK_BRACKET, _WEB_ADDRESS, _KNOWN_HANDLE, _SITE_NAMES, _NEW_HANDLE):
        text = pattern.sub(" ", text)
    text = re.sub(r"-\s*x2\s*(?=\.\w{2,4}$|$)", " ", text)  # cut-off "x264"
    return text.strip(" ._-|~")


@dataclass
class ExtractedMetadata:
    title: str
    normalized_title: str
    season_number: Optional[int] = None
    episode_number: Optional[int] = None
    part_number: Optional[int] = None
    part_label: Optional[str] = None
    year: Optional[int] = None
    language: str = "Unknown"
    quality: str = "Unknown"
    file_format: str = "Unknown"
    release_type: Optional[str] = None
    category: str = "movie"
    metadata_confidence: float = 1.0
    is_unclassified: bool = False


def extract_metadata(filename: str, caption: Optional[str] = None) -> ExtractedMetadata:
    """Extract structured metadata from a media filename and optional Telegram caption."""
    raw_name = (filename or "").strip()
    base_name, ext = os.path.splitext(raw_name)
    file_format = FORMAT_ALIASES.get(ext.lstrip(".").lower(), "Unknown")

    base_name = _strip_junk(base_name) or base_name
    combined = f"{base_name} {_strip_junk(caption or '')}".strip()
    working = re.sub(r"[._]+", " ", base_name)
    full_text = re.sub(r"[._]+", " ", combined)

    season: Optional[int] = None
    episode: Optional[int] = None
    part_number: Optional[int] = None
    part_label: Optional[str] = None
    year: Optional[int] = None
    language = "Unknown"
    quality = "Unknown"
    release_type: Optional[str] = None

    # 0. Everything AFTER the season/episode marker is an episode title (or tags), not
    #    part of the show name: "Call Me Bae S01E04 Bae Cracks The Code" -> "Call Me Bae".
    #    This keeps all episodes of one show under ONE show record.
    cut = re.search(
        r"\b(?:s\d{1,3}\s*[-.\s]*e?p?\d{0,4}|season\s*\d{1,3}|seazon\s*\d{1,3}|episode\s*\d{1,4})\b",
        working,
        flags=re.IGNORECASE,
    )
    if cut:
        prefix = working[: cut.start()]
        if re.search(r"[A-Za-z]{2,}", prefix):
            working = prefix

    # 0b. "King HDTC XYZ" -> "King" (only when a real name comes before the tag)
    tag = _PRINT_TAG.search(working)
    if tag:
        prefix = working[: tag.start()]
        if re.search(r"[A-Za-z0-9]", prefix):
            working = prefix
        else:
            working = _PRINT_TAG.sub(" ", working)

    # 1. Combined SxxEyy
    comb = re.search(
        r"\b(?:s|season|seazon)\s*(\d{1,3})\s*[-.\s]*\s*(?:ep?|episode)\s*(\d{1,4})\b",
        full_text,
        flags=re.IGNORECASE,
    )
    if comb:
        season = int(comb.group(1))
        episode = int(comb.group(2))
        working = re.sub(
            r"\b(?:s|season|seazon)\s*\d{1,3}\s*[-.\s]*\s*(?:ep?|episode)\s*\d{1,4}\b",
            " ",
            working,
            flags=re.IGNORECASE,
        )

    # 2. Separate season / episode
    if season is None:
        sm = re.search(r"\b(?:season|seazon)\s*(\d{1,3})\b|\bs(\d{1,3})\b", full_text, flags=re.IGNORECASE)
        if sm:
            season = int(sm.group(1) or sm.group(2))
            working = re.sub(
                r"\b(?:season|seazon)\s*\d{1,3}\b|\bs\d{1,3}\b", " ", working, flags=re.IGNORECASE
            )

    if episode is None:
        em = re.search(r"\b(?:episode|ep|e)\s*(\d{1,4})\b", full_text, flags=re.IGNORECASE)
        if em:
            episode = int(em.group(1))
            working = re.sub(r"\b(?:episode|ep|e)\s*\d{1,4}\b", " ", working, flags=re.IGNORECASE)

    # 3. Chapter / Part
    pm = re.search(r"\b(chapter|chaptr|ch|part|pt)\s*[-:.]?\s*(\d{1,2})\b", full_text, flags=re.IGNORECASE)
    if pm:
        part_number = int(pm.group(2))
        prefix = "Chapter" if pm.group(1).lower().startswith("ch") else "Part"
        part_label = f"{prefix} {part_number}"
        working = re.sub(
            r"\b(?:chapter|chaptr|ch|part|pt)\s*[-:.]?\s*\d{1,2}\b", " ", working, flags=re.IGNORECASE
        )

    # 4. Quality (collect ALL qualities, e.g. "480p 720p 1080p" -> "480p / 720p / 1080p")
    q_pattern = r"\b(480p|720p|1080p|1440p|2160p|4320p|4k|2k|8k|uhd)\b"
    found_q: list = []
    for q in re.finditer(q_pattern, full_text, flags=re.IGNORECASE):
        qname = QUALITY_ALIASES.get(q.group(1).lower(), q.group(1))
        if qname not in found_q:
            found_q.append(qname)
    if found_q:
        quality = " / ".join(found_q)
        working = re.sub(q_pattern, " ", working, flags=re.IGNORECASE)

    # 5. Release type
    for rtype in RELEASE_TYPES:
        if re.search(rf"\b{re.escape(rtype)}\b", full_text, flags=re.IGNORECASE):
            release_type = rtype
            working = re.sub(rf"\b{re.escape(rtype)}\b", " ", working, flags=re.IGNORECASE)
            break

    # Remaining source tags ("WEBRIP BLURAY") and cut-off ones ("HDT", "ORG").
    working = re.sub(r"\b(?:web[\s-]?dl|web[\s-]?rip|blu[\s-]?ray|hdrip|dvdrip|hdtv|predvd)\b", " ", working, flags=re.IGNORECASE)
    working = re.sub(r"\b(?:HDT|ORG|HD|TRUE|UNRATED)\b|[x×]26[45]|\bDDP?\+?\s?5(?:\s1)?\b", " ", working)
    working = re.sub(r"\b(?:mkv|mp4|fan[\s-]?dub)\b", " ", working, flags=re.IGNORECASE)
    working = re.sub(r"(?<=\S)\s+\b(?:hollywood|south)\s+movie\b.*$", " ", working, flags=re.IGNORECASE)

    # 6. Language (collect ALL languages, e.g. "Hindi + Tamil")
    lang_pattern = r"\b(" + "|".join(re.escape(k) for k in sorted(LANGUAGE_ALIASES.keys(), key=len, reverse=True)) + r")\b"

    def _valid_lang(text: str, m: "re.Match") -> bool:
        # Short aliases (ben, tel, mal, tam...) at the very start are title words, e.g. "Ben 10"
        alias = m.group(1).lower()
        return not (len(alias) <= 3 and not text[:m.start()].strip())

    found_languages: list = []
    for lm in re.finditer(lang_pattern, full_text, flags=re.IGNORECASE):
        if not _valid_lang(full_text, lm):
            continue
        lang_name = LANGUAGE_ALIASES.get(lm.group(1).lower())
        if lang_name and lang_name not in found_languages:
            found_languages.append(lang_name)
    # "Dual Audio" / "Multi Audio" are not languages; keep them only if nothing else was found.
    real_languages = [x for x in found_languages if x != "Multi-Audio"]
    if real_languages:
        found_languages = real_languages
    if found_languages:
        language = " + ".join(found_languages)
        working = re.sub(
            lang_pattern,
            lambda m: " " if _valid_lang(working, m) else m.group(0),
            working,
            flags=re.IGNORECASE,
        )

    # 7. Year
    year_re = r"(?<![A-Za-z0-9])(19\d{2}|20[0-4]\d)(?![A-Za-z0-9])"
    found_years = (
        list(re.finditer(r"\(\s*" + year_re + r"\s*\)", working))
        or list(re.finditer(year_re, working))
        or list(re.finditer(year_re, full_text))
    )
    if found_years:
        ym = found_years[-1]
        cand_year = int(ym.group(1))
        if ym.string is working and re.search(r"[A-Za-z]", working[: ym.start()]):
            year = cand_year
            working = working[: ym.start()]  # "Movie 2023 Gujarati SO" -> "Movie"
        else:
            rem = re.sub(rf"\b{cand_year}\b", " ", working).strip()
            if rem:
                year = cand_year
                working = rem

    # 7b. Season-pack words must never become part of the show title
    working = re.sub(
        r"\b(complete|completed|full\s+season|all\s+episodes?|all\s+eps?|batch|pack)\b",
        " ",
        working,
        flags=re.IGNORECASE,
    )

    # 8. Strip common codec/audio tags from title
    working = re.sub(
                r"\b(x264|x265|hevc|avc|h264|h265|10bit|8bit|aac|ac3|dts|atmos|esub|esubs|msub|nf|amzn|dsnp|dual|multi|audio|subs|hq|uncut|web|dl|rip)\b",
        " ",
        working,
        flags=re.IGNORECASE,
    )
    working = re.sub(r"[\[\]\(\){}+&]", " ", working)
    clean_title = re.sub(r"\s+", " ", working).strip(" -_:")
    clean_title = re.sub(r"\s+20[12]$", "", clean_title)  # filename cut in the middle of a year
    if part_label:
        display_title = f"{clean_title} {part_label}".strip()
    else:
        display_title = clean_title or base_name

    # Determine category & confidence
    if season is not None or episode is not None:
        category = "tv_show"
    elif re.search(r"\banime\b", full_text, flags=re.IGNORECASE):
        category = "anime"
    elif re.search(r"\bdocumentary\b", full_text, flags=re.IGNORECASE):
        category = "documentary"
    else:
        category = "movie"

    is_unclassified = False
    confidence = 0.95
    # If filename hints at episodic content (e.g., "ep" or "season" word present) without parsed numbers
    if (season is None and episode is None) and re.search(r"\b(episode|season|ep)\b", full_text, flags=re.IGNORECASE):
        is_unclassified = True
        confidence = 0.45
    elif not clean_title:
        is_unclassified = True
        confidence = 0.30
    elif quality == "Unknown" and language == "Unknown":
        confidence = 0.75

    return ExtractedMetadata(
        title=display_title,
        normalized_title=normalize_title(clean_title or display_title),
        season_number=season,
        episode_number=episode,
        part_number=part_number,
        part_label=part_label,
        year=year,
        language=language,
        quality=quality,
        file_format=file_format,
        release_type=release_type,
        category=category,
        metadata_confidence=confidence,
        is_unclassified=is_unclassified,
    )
