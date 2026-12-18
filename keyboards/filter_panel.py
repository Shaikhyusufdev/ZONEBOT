"""Filter panel that is attached BELOW the current results keyboard.

Only 5 filters: Language, Quality, Year, Season, Episode.
Their options are FIXED lists (no database query), so every tap is instant.
Everything works on the message's existing inline keyboard, so the results
text and result buttons stay untouched while the filter rows are added/removed.
"""

import math
from typing import Any, Dict, List, Optional, Tuple

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from utils.helpers import FILE_SIZE_LABELS, escape_html

Row = List[InlineKeyboardButton]

CATEGORY_LABELS = {
    "language": "🌐 Language",
    "year": "📅 Year",
    "quality": "📺 Quality",
    "category": "🎞 Category",
    "season": "📂 Season",
    "episode": "🎬 Episode",
    "file_size": "💾 File Size",
    "file_format": "📁 Format",
    "source_id": "📡 Source",
}

# ---------------------------------------------------------------------------
# FIXED OPTION LISTS  ->  (value stored in the database, label on the button)
# Edit these lists to add/remove options.
# ---------------------------------------------------------------------------
LANGUAGE_OPTIONS: List[Tuple[str, str]] = [
    ("Hindi", "Hindi"),
    ("English", "English"),
    ("Multi Audio", "Multi Language"),  # stored value must match the database
    ("Dual Audio", "Dual Language"),    # stored value must match the database
    ("Tamil", "Tamil"),
    ("Malayalam", "Malayalam"),
    ("Telugu", "Telugu"),
    ("Kannada", "Kannada"),
    ("Bengali", "Bengali"),
    ("Korean", "Korean"),
    ("Japanese", "Japanese"),
]
QUALITY_OPTIONS: List[Tuple[str, str]] = [
    (q, q) for q in ("480p", "720p", "1080p", "1440p", "2160p")
]
YEAR_OPTIONS: List[Tuple[str, str]] = [(str(y), str(y)) for y in range(2027, 1999, -1)]  # newest first
SEASON_OPTIONS: List[Tuple[str, str]] = [(str(n), str(n)) for n in range(1, 31)]
EPISODE_OPTIONS: List[Tuple[str, str]] = [(str(n), str(n)) for n in range(1, 1000)]

_STATIC: Dict[str, List[Tuple[str, str]]] = {
    "language": LANGUAGE_OPTIONS,
    "quality": QUALITY_OPTIONS,
    "year": YEAR_OPTIONS,
    "season": SEASON_OPTIONS,
    "episode": EPISODE_OPTIONS,
}

# category -> (buttons per page, buttons per row)
LAYOUT: Dict[str, Tuple[int, int]] = {
    "language": (12, 3),
    "quality": (6, 3),
    "year": (16, 4),
    "season": (20, 5),
    "episode": (30, 6),
}

ACTIVE_CATEGORIES = tuple(_STATIC)

# Callback prefixes that belong to the panel (everything else is "base" keyboard).
PANEL_PREFIXES = (
    "flt:menu",
    "flt:cat:",
    "flt:set:",
    "flt:apply",
    "flt:reset",
    "flt:back_results",
    "flt:noop",
)


# ---------------------------------------------------------------- text helpers
def _active_parts(filters: Optional[Dict[str, Any]]) -> List[str]:
    parts: List[str] = []
    for k, v in (filters or {}).items():
        if v is None or v == [] or v == "":
            continue
        lbl = CATEGORY_LABELS.get(k, k)
        if k == "file_size":
            val_txt = FILE_SIZE_LABELS.get(str(v), str(v))
        elif isinstance(v, list):
            val_txt = ", ".join(str(x) for x in v)
        else:
            val_txt = str(v)
        parts.append(f"• <b>{lbl}:</b> {escape_html(val_txt)}")
    return parts


def format_active_filters(filters: Optional[Dict[str, Any]]) -> str:
    parts = _active_parts(filters)
    return "\n".join(parts) if parts else "<i>None selected</i>"


def active_filters_lines(filters: Optional[Dict[str, Any]]) -> str:
    """Like format_active_filters but returns '' when nothing is selected."""
    return "\n".join(_active_parts(filters))


# ------------------------------------------------------------- markup helpers
def rows_of(markup: Optional[InlineKeyboardMarkup]) -> List[Row]:
    if markup is None:
        return []
    return [list(r) for r in markup.inline_keyboard]


def _is_panel_button(btn: InlineKeyboardButton) -> bool:
    return (btn.callback_data or "").startswith(PANEL_PREFIXES)


def is_open(markup: Optional[InlineKeyboardMarkup]) -> bool:
    return any((b.callback_data or "") == "flt:apply" for r in rows_of(markup) for b in r)


def strip_panel(rows: List[Row]) -> List[Row]:
    out: List[Row] = []
    for row in rows:
        kept = [b for b in row if not _is_panel_button(b)]
        if kept:
            out.append(kept)
    return out


def _split_tail(rows: List[Row]) -> Tuple[List[Row], List[Row]]:
    """Trailing rows made only of nav:* buttons (New Search / Home) stay at the bottom."""
    i = len(rows)
    while i > 0 and all((b.callback_data or "").startswith("nav:") for b in rows[i - 1]):
        i -= 1
    return rows[:i], rows[i:]


def with_panel(rows: List[Row], panel_rows: List[Row]) -> InlineKeyboardMarkup:
    """results buttons + page nav  ->  PANEL  ->  New Search / Home."""
    head, tail = _split_tail(strip_panel(rows))
    return InlineKeyboardMarkup(inline_keyboard=head + panel_rows + tail)


def without_panel(rows: List[Row]) -> InlineKeyboardMarkup:
    """Remove the panel and put the single '🎛 Filters' button back."""
    head, tail = _split_tail(strip_panel(rows))
    btn = InlineKeyboardButton(text="🎛 Filters", callback_data="flt:menu")
    if tail and len(tail[0]) == 1:
        tail[0] = tail[0] + [btn]
    else:
        head = head + [[btn]]
    return InlineKeyboardMarkup(inline_keyboard=head + tail)


# ------------------------------------------------------------------ panel rows
def _mark(active: Dict[str, Any], label: str, key: str) -> str:
    val = active.get(key)
    if val is not None and val != [] and val != "":
        return f"{label} ✓"
    return label


def main_rows(active_filters: Optional[Dict[str, Any]]) -> List[Row]:
    a = active_filters or {}
    B = InlineKeyboardButton
    return [
        [
            B(text=_mark(a, "🌐 Language", "language"), callback_data="flt:cat:language:1"),
            B(text=_mark(a, "📺 Quality", "quality"), callback_data="flt:cat:quality:1"),
            B(text=_mark(a, "📅 Year", "year"), callback_data="flt:cat:year:1"),
        ],
        [
            B(text=_mark(a, "📂 Season", "season"), callback_data="flt:cat:season:1"),
            B(text=_mark(a, "🎬 Episode", "episode"), callback_data="flt:cat:episode:1"),
        ],
        [
            B(text="✅ Apply", callback_data="flt:apply"),
            B(text="🔄 Reset", callback_data="flt:reset"),
            B(text="✖️ Close", callback_data="flt:back_results"),
        ],
    ]


def options_rows(
    category: str,
    selected_value: Any,
    page: int = 1,
) -> Tuple[List[Row], int, int]:
    """Option buttons of one category (fixed list, small buttons, paged)."""
    options = _STATIC.get(category, [])
    page_size, per_row = LAYOUT.get(category, (12, 3))
    total = max(1, math.ceil(len(options) / page_size))
    page = min(max(1, page), total)
    chunk = options[(page - 1) * page_size : page * page_size]

    B = InlineKeyboardButton
    title = CATEGORY_LABELS.get(category, category)
    header = title if total == 1 else f"{title} • {page}/{total}"
    rows: List[Row] = [[B(text=header, callback_data="flt:noop")]]

    buttons: Row = []
    for val_str, label in chunk:
        is_sel = selected_value is not None and str(selected_value) == val_str
        prefix = "✅ " if is_sel else ""
        buttons.append(
            B(text=f"{prefix}{label}", callback_data=f"flt:set:{category}:{val_str}:{page}")
        )
    for i in range(0, len(buttons), per_row):
        rows.append(buttons[i : i + per_row])

    if total > 1:
        nav: Row = []
        if total > 5 and page > 1:
            nav.append(B(text="⏪ -5", callback_data=f"flt:cat:{category}:{max(1, page - 5)}"))
        if page > 1:
            nav.append(B(text="⬅️ Prev", callback_data=f"flt:cat:{category}:{page - 1}"))
        if page < total:
            nav.append(B(text="Next ➡️", callback_data=f"flt:cat:{category}:{page + 1}"))
        if total > 5 and page < total:
            nav.append(B(text="+5 ⏩", callback_data=f"flt:cat:{category}:{min(total, page + 5)}"))
        rows.append(nav)

    rows.append(
        [
            B(text="✅ Apply", callback_data="flt:apply"),
            B(text="🔙 Filters", callback_data="flt:menu"),
            B(text="✖️ Close", callback_data="flt:back_results"),
        ]
    )
    return rows, page, total
