"""Advanced paginated filter system keyboards."""

from typing import Any, Dict, List, Tuple
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from utils.pagination import paginate_sequence


def filter_main_keyboard(active_filters: Dict[str, Any]) -> InlineKeyboardMarkup:
    builder = InlineKeyboardBuilder()

    def _mark(label: str, key: str) -> str:
        val = active_filters.get(key)
        if val is not None and val != [] and val != "":
            return f"{label} ✓"
        return label

    builder.row(
        InlineKeyboardButton(text=_mark("🌐 Language", "language"), callback_data="flt:cat:language:1"),
        InlineKeyboardButton(text=_mark("📅 Year", "year"), callback_data="flt:cat:year:1"),
    )
    builder.row(
        InlineKeyboardButton(text=_mark("📺 Quality", "quality"), callback_data="flt:cat:quality:1"),
        InlineKeyboardButton(text=_mark("🎞 Category", "category"), callback_data="flt:cat:category:1"),
    )
    builder.row(
        InlineKeyboardButton(text=_mark("📂 Season", "season"), callback_data="flt:cat:season:1"),
        InlineKeyboardButton(text=_mark("🎬 Episode", "episode"), callback_data="flt:cat:episode:1"),
    )
    builder.row(
        InlineKeyboardButton(text=_mark("💾 File Size", "file_size"), callback_data="flt:cat:file_size:1"),
        InlineKeyboardButton(text=_mark("📁 Format", "file_format"), callback_data="flt:cat:file_format:1"),
    )
    builder.row(
        InlineKeyboardButton(text=_mark("📡 Source", "source_id"), callback_data="flt:cat:source_id:1"),
    )
    builder.row(
        InlineKeyboardButton(text="✅ Apply Filters", callback_data="flt:apply"),
        InlineKeyboardButton(text="🔄 Reset Filters", callback_data="flt:reset"),
    )
    builder.row(InlineKeyboardButton(text="🔙 Back to Results", callback_data="flt:back_results"))
    return builder.as_markup()


def filter_options_keyboard(
    category: str,
    options: List[Tuple[str, str]],  # (value_str, display_label)
    selected_value: Any,
    page: int = 1,
    page_size: int = 20,
) -> tuple[InlineKeyboardMarkup, int, int]:
    paged = paginate_sequence(options, page=page, page_size=page_size)
    builder = InlineKeyboardBuilder()

    buttons = []
    for val_str, label in paged.items:
        is_sel = False
        if isinstance(selected_value, list):
            is_sel = val_str in [str(x) for x in selected_value]
        elif selected_value is not None:
            is_sel = str(selected_value) == val_str
        prefix = "✅ " if is_sel else ""
        buttons.append(
            InlineKeyboardButton(
                text=f"{prefix}{label}",
                callback_data=f"flt:set:{category}:{val_str}:{paged.page}",
            )
        )

    for i in range(0, len(buttons), 2):
        builder.row(*buttons[i : i + 2])

    nav_row = []
    if paged.has_prev:
        nav_row.append(
            InlineKeyboardButton(
                text="⬅️ Previous",
                callback_data=f"flt:cat:{category}:{paged.page - 1}",
            )
        )
    if paged.has_next:
        nav_row.append(
            InlineKeyboardButton(
                text="➡️ Next",
                callback_data=f"flt:cat:{category}:{paged.page + 1}",
            )
        )
    if nav_row:
        builder.row(*nav_row)

    builder.row(
        InlineKeyboardButton(text="✅ Apply Filters", callback_data="flt:apply"),
        InlineKeyboardButton(text="🔙 Back to Filters", callback_data="flt:menu"),
    )
    return builder.as_markup(), paged.page, paged.total_pages
