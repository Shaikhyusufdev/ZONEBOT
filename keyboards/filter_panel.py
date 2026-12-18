"""Filter panel that is attached BELOW the current results keyboard.

Everything here works on the message's existing inline keyboard, so the results
text and result buttons stay untouched while the filter rows are added/removed.
"""

from typing import Any, Dict, List, Optional, Tuple

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from utils.helpers import FILE_SIZE_LABELS, escape_html
from utils.pagination import paginate_sequence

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
            B(text=_mark(a, "📅 Year", "year"), callback_data="flt:cat:year:1"),
        ],
        [
            B(text=_mark(a, "📺 Quality", "quality"), callback_data="flt:cat:quality:1"),
            B(text=_mark(a, "🎞 Category", "category"), callback_data="flt:cat:category:1"),
        ],
        [
            B(text=_mark(a, "📂 Season", "season"), callback_data="flt:cat:season:1"),
            B(text=_mark(a, "🎬 Episode", "episode"), callback_data="flt:cat:episode:1"),
        ],
        [
            B(text=_mark(a, "💾 File Size", "file_size"), callback_data="flt:cat:file_size:1"),
            B(text=_mark(a, "📁 Format", "file_format"), callback_data="flt:cat:file_format:1"),
        ],
        [B(text=_mark(a, "📡 Source", "source_id"), callback_data="flt:cat:source_id:1")],
        [
            B(text="✅ Apply", callback_data="flt:apply"),
            B(text="🔄 Reset", callback_data="flt:reset"),
            B(text="✖️ Close", callback_data="flt:back_results"),
        ],
    ]


def options_rows(
    category: str,
    options: List[Tuple[str, str]],  # (value_str, display_label)
    selected_value: Any,
    page: int = 1,
    page_size: int = 8,
) -> Tuple[List[Row], int, int]:
    paged = paginate_sequence(options, page=page, page_size=page_size)
    B = InlineKeyboardButton
    rows: List[Row] = []

    title = CATEGORY_LABELS.get(category, category)
    rows.append([B(text=f"{title} • {paged.page}/{paged.total_pages}", callback_data="flt:noop")])

    buttons: Row = []
    for val_str, label in paged.items:
        if isinstance(selected_value, list):
            is_sel = val_str in [str(x) for x in selected_value]
        elif selected_value is not None:
            is_sel = str(selected_value) == val_str
        else:
            is_sel = False
        prefix = "✅ " if is_sel else ""
        buttons.append(
            B(text=f"{prefix}{label}", callback_data=f"flt:set:{category}:{val_str}:{paged.page}")
        )
    for i in range(0, len(buttons), 2):
        rows.append(buttons[i : i + 2])

    nav: Row = []
    if paged.has_prev:
        nav.append(B(text="⬅️ Previous", callback_data=f"flt:cat:{category}:{paged.page - 1}"))
    if paged.has_next:
        nav.append(B(text="➡️ Next", callback_data=f"flt:cat:{category}:{paged.page + 1}"))
    if nav:
        rows.append(nav)

    rows.append(
        [
            B(text="✅ Apply", callback_data="flt:apply"),
            B(text="🔙 Filters", callback_data="flt:menu"),
            B(text="✖️ Close", callback_data="flt:back_results"),
        ]
    )
    return rows, paged.page, paged.total_pages
