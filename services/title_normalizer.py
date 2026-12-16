"""Text normalization and canonicalization utilities for intelligent media search."""

import re
import unicodedata
from typing import List

_NOISE_WORDS = {
    "480p", "720p", "1080p", "1440p", "2160p", "4k", "uhd", "hd", "fhd", "qhd",
    "webdl", "web-dl", "webrip", "bluray", "blu-ray", "brrip", "hdrip", "dvdrip",
    "x264", "x265", "hevc", "avc", "h264", "h265", "10bit", "8bit",
    "aac", "ac3", "dts", "dd5", "atmos",
    "mkv", "mp4", "avi", "webm", "mov", "flv",
    "hindi", "english", "tamil", "telugu", "malayalam", "kannada", "bengali",
    "korean", "japanese", "dual", "multi", "audio", "esub", "msub", "sub",
}


def normalize_title(text: str) -> str:
    """Normalize a media title for consistent matching."""
    if not text:
        return ""
    text = unicodedata.normalize("NFKC", text).lower()
    text = re.sub(r"[._\-:/\\|]+", " ", text)
    text = re.sub(r"[^a-z0-9\s]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def compact_title(text: str) -> str:
    """Remove all spaces from normalized title (e.g., 'bigg boss' -> 'biggboss')."""
    return normalize_title(text).replace(" ", "")


def dedup_chars(text: str) -> str:
    """Collapse consecutive repeated characters (e.g., 'biggbosss' -> 'bigbos')."""
    compacted = compact_title(text)
    if not compacted:
        return ""
    out = [compacted[0]]
    for ch in compacted[1:]:
        if ch != out[-1]:
            out.append(ch)
    return "".join(out)


def dedup_words(text: str) -> str:
    """Collapse consecutive repeated characters per word while keeping spaces."""
    norm = normalize_title(text)
    if not norm:
        return ""
    words = []
    for word in norm.split():
        buf = [word[0]]
        for ch in word[1:]:
            if ch != buf[-1]:
                buf.append(ch)
        words.append("".join(buf))
    return " ".join(words)


def tokenize_title(text: str) -> List[str]:
    norm = normalize_title(text)
    return [tok for tok in norm.split() if tok and tok not in _NOISE_WORDS]


def strip_noise_tokens(text: str) -> str:
    norm = normalize_title(text)
    tokens = [tok for tok in norm.split() if tok not in _NOISE_WORDS]
    return " ".join(tokens).strip()
