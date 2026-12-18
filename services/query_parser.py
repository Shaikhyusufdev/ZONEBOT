"""Intelligent natural-language search query parser."""

import re
from dataclasses import dataclass
from typing import Optional

from services.title_normalizer import normalize_title

LANGUAGE_ALIASES = {
    "hindi": "Hindi",
    "hin": "Hindi",
    "english": "English",
    "eng": "English",
    "tamil": "Tamil",
    "tam": "Tamil",
    "telugu": "Telugu",
    "tel": "Telugu",
    "malayalam": "Malayalam",
    "mal": "Malayalam",
    "kannada": "Kannada",
    "kan": "Kannada",
    "bengali": "Bengali",
    "ben": "Bengali",
    "korean": "Korean",
    "kor": "Korean",
    "japanese": "Japanese",
    "jap": "Japanese",
    "jpn": "Japanese",
    "multi-audio": "Multi-Audio",
    "multi audio": "Multi-Audio",
    "multiaudio": "Multi-Audio",
    "dual audio": "Multi-Audio",
    "dual-audio": "Multi-Audio",
}

QUALITY_ALIASES = {
    "480p": "480p",
    "720p": "720p",
    "1080p": "1080p",
    "1440p": "1440p",
    "2160p": "2160p / 4K",
    "4k": "2160p / 4K",
    "2k": "2160p / 4K",
    "uhd": "2160p / 4K",
    "4320p": "2160p / 4K",
    "8k": "2160p / 4K",

}

FORMAT_ALIASES = {
    "mkv": "MKV",
    "mp4": "MP4",
    "avi": "AVI",
    "webm": "WEBM",
    "mov": "MOV",
}

CATEGORY_HINTS = {
    "movie": "movie",
    "movies": "movie",
    "film": "movie",
    "anime": "anime",
    "documentary": "documentary",
    "doc": "documentary",
    "series": "tv_show",
    "show": "tv_show",
    "shows": "tv_show",
}


@dataclass
class ParsedQuery:
    raw_query: str
    title: str
    normalized_title: str
    season: Optional[int] = None
    episode: Optional[int] = None
    part_number: Optional[int] = None
    part_label: Optional[str] = None
    year: Optional[int] = None
    language: Optional[str] = None
    quality: Optional[str] = None
    file_format: Optional[str] = None
    category: Optional[str] = None
    ambiguous_number: Optional[int] = None


def parse_query(raw_query: str) -> ParsedQuery:
    """Parse a natural-language user query into structured search constraints."""
    text = (raw_query or "").strip()
    working = re.sub(r"[._]+", " ", text)

    season: Optional[int] = None
    episode: Optional[int] = None
    part_number: Optional[int] = None
    part_label: Optional[str] = None
    year: Optional[int] = None
    language: Optional[str] = None
    quality: Optional[str] = None
    file_format: Optional[str] = None
    category: Optional[str] = None
    ambiguous_number: Optional[int] = None

    # 1. Combined SxxEyy / Sxx Eyy / Sxx EPyy
    comb_match = re.search(
        r"\b(?:s|season|seazon|sn)\s*(\d{1,3})\s*[-_.\s]*\s*(?:ep?|episode)\s*\.?\s*(\d{1,4})\b",
        working,
        flags=re.IGNORECASE,
    )
    if comb_match:
        season = int(comb_match.group(1))
        episode = int(comb_match.group(2))
        working = working[: comb_match.start()] + " " + working[comb_match.end() :]

    # 2. Standalone Season
    if season is None:
        s_match = re.search(
            r"\b(?:season|seazon|seasn|szn|sn)\s*[-:.]?\s*(\d{1,3})\b|\bs(\d{1,3})\b",
            working,
            flags=re.IGNORECASE,
        )
        if s_match:
            val = s_match.group(1) or s_match.group(2)
            season = int(val)
            working = working[: s_match.start()] + " " + working[s_match.end() :]

    # 3. Standalone Episode
    if episode is None:
        e_match = re.search(
            r"\b(?:episode|episod|ep|e)\s*[-:.]?\s*(\d{1,4})\b",
            working,
            flags=re.IGNORECASE,
        )
        if e_match:
            episode = int(e_match.group(1))
            working = working[: e_match.start()] + " " + working[e_match.end() :]

    # 4. Chapter / Part (with common misspellings like chaptr, chptr)
    part_match = re.search(
        r"\b(chapter|chaptr|chptr|ch|part|prt|pt)\s*[-:.]?\s*(\d{1,2})\b",
        working,
        flags=re.IGNORECASE,
    )
    if part_match:
        kw = part_match.group(1).lower()
        part_number = int(part_match.group(2))
        prefix = "Chapter" if kw.startswith("ch") else "Part"
        part_label = f"{prefix} {part_number}"
        working = working[: part_match.start()] + " " + working[part_match.end() :]

    # 5. Quality
    q_match = re.search(r"\b(480p|720p|1080p|1440p|2160p|4k)\b", working, flags=re.IGNORECASE)
    if q_match:
        quality = QUALITY_ALIASES.get(q_match.group(1).lower())
        working = working[: q_match.start()] + " " + working[q_match.end() :]

    # 6. File format
    fmt_match = re.search(r"\b(mkv|mp4|avi|webm|mov)\b", working, flags=re.IGNORECASE)
    if fmt_match:
        file_format = FORMAT_ALIASES.get(fmt_match.group(1).lower())
        working = working[: fmt_match.start()] + " " + working[fmt_match.end() :]

    # 7. Language
    lang_pattern = r"\b(" + "|".join(re.escape(k) for k in sorted(LANGUAGE_ALIASES.keys(), key=len, reverse=True)) + r")\b"
    lang_match = re.search(lang_pattern, working, flags=re.IGNORECASE)
    if lang_match:
        language = LANGUAGE_ALIASES.get(lang_match.group(1).lower())
        working = working[: lang_match.start()] + " " + working[lang_match.end() :]

    # 8. Year (1900-2049) - only if there are other words before/after so pure year titles like '2012' aren't erased
    year_match = re.search(r"\b(19\d{2}|20[0-4]\d)\b", working)
    if year_match:
        remaining_without_year = (working[: year_match.start()] + " " + working[year_match.end() :]).strip()
        if remaining_without_year:
            year = int(year_match.group(1))
            working = remaining_without_year

    # 9. Category hint
    cat_pattern = r"\b(" + "|".join(CATEGORY_HINTS.keys()) + r")\b"
    cat_match = re.search(cat_pattern, working, flags=re.IGNORECASE)
    if cat_match:
        category = CATEGORY_HINTS.get(cat_match.group(1).lower())
        remaining = (working[: cat_match.start()] + " " + working[cat_match.end() :]).strip()
        if remaining:
            working = remaining

    # 10. Trailing standalone 1-2 digit number (e.g., "big boss 20") when no season/part is set
    if season is None and part_number is None:
        trail_num = re.search(r"^(.*\S)\s+(\d{1,2})$", working.strip())
        if trail_num:
            ambiguous_number = int(trail_num.group(2))
            working = trail_num.group(1)

    cleaned_title = re.sub(r"\s+", " ", working).strip(" -_:")
    norm_title = normalize_title(cleaned_title)

    return ParsedQuery(
        raw_query=raw_query,
        title=cleaned_title,
        normalized_title=norm_title,
        season=season,
        episode=episode,
        part_number=part_number,
        part_label=part_label,
        year=year,
        language=language,
        quality=quality,
        file_format=file_format,
        category=category,
        ambiguous_number=ambiguous_number,
    )
