"""Fuzzy title matching using RapidFuzz, token overlap, and character deduplication."""

from dataclasses import dataclass
from typing import Iterable, Optional
from rapidfuzz import fuzz

from services.title_normalizer import compact_title, dedup_chars, normalize_title


@dataclass
class MatchScore:
    exact_match: bool
    normalized_match: bool
    alias_match: bool
    token_score: float
    fuzzy_score: float
    combined_score: float


def score_title_match(
    query_title: str,
    candidate_title: str,
    candidate_normalized: Optional[str] = None,
    aliases: Optional[Iterable[str]] = None,
) -> MatchScore:
    """Compute hierarchical match score between a query title and a candidate show/media."""
    q_raw = (query_title or "").strip()
    c_raw = (candidate_title or "").strip()
    q_norm = normalize_title(q_raw)
    c_norm = candidate_normalized or normalize_title(c_raw)

    if not q_norm or not c_norm:
        return MatchScore(False, False, False, 0.0, 0.0, 0.0)

    exact_match = q_raw.lower() == c_raw.lower()
    normalized_match = q_norm == c_norm

    alias_match = False
    best_alias_fuzzy = 0.0
    if aliases:
        for alias in aliases:
            a_norm = normalize_title(alias)
            if not a_norm:
                continue
            if q_norm == a_norm or compact_title(q_norm) == compact_title(a_norm):
                alias_match = True
                best_alias_fuzzy = 100.0
                break
            best_alias_fuzzy = max(best_alias_fuzzy, float(fuzz.WRatio(q_norm, a_norm)))

    # Compact & dedup comparisons catch missing/extra/repeated letters like 'biggboss', 'bigg bosss', 'big boss'
    q_compact = compact_title(q_norm)
    c_compact = compact_title(c_norm)
    q_dedup = dedup_chars(q_norm)
    c_dedup = dedup_chars(c_norm)

    if q_compact == c_compact or q_dedup == c_dedup:
        normalized_match = True

    token_score = float(fuzz.token_set_ratio(q_norm, c_norm))
    w_ratio = float(fuzz.WRatio(q_norm, c_norm))
    compact_ratio = float(fuzz.ratio(q_compact, c_compact))
    dedup_ratio = float(fuzz.ratio(q_dedup, c_dedup))

    fuzzy_score = max(w_ratio, compact_ratio, dedup_ratio, best_alias_fuzzy)

    # Hierarchical weighting
    base = 0.0
    if exact_match:
        base += 1000.0
    if normalized_match:
        base += 800.0
    if alias_match:
        base += 700.0

    combined = base + (token_score * 0.45) + (fuzzy_score * 0.55)
    return MatchScore(
        exact_match=exact_match,
        normalized_match=normalized_match,
        alias_match=alias_match,
        token_score=token_score,
        fuzzy_score=fuzzy_score,
        combined_score=combined,
    )
