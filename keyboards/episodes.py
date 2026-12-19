"""Paginated Episode Browser keyboard."""

from typing import List
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.utils.keyboard import InlineKeyboardBuilder

from utils.pagination import paginate_sequence


def episode_browser_keyboard(
    show_id: str,
    season_number: int,
    episode_numbers: List[int],
    page: int = 1,
    page_size: int = 20,
    has_pack: bool = False,
) -> tuple[InlineKeyboardMarkup, int, int, List[int]]:
    sorted_eps = sorted(set(episode_numbers))
    paged = paginate_sequence(sorted_eps, page=page, page_size=page_size)
    builder = InlineKeyboardBuilder()

    if has_pack:
        builder.row(
            InlineKeyboardButton(
                text="📦 Complete Season (Full Pack)",
                callback_data=f"ep:pack:{show_id}:{season_number}",
            )
        )

    buttons = [
        InlineKeyboardButton(
            text=f"Episode {ep}",
            callback_data=f"ep:select:{show_id}:{season_number}:{ep}",
        )
        for ep in paged.items
    ]
    for i in range(0, len(buttons), 2):
        builder.row(*buttons[i : i + 2])

    nav_row = []
    if paged.has_prev:
        nav_row.append(
            InlineKeyboardButton(
                text="⬅️ Previous",
                callback_data=f"episodes:open:{show_id}:{season_number}:{paged.page - 1}",
            )
        )
    if paged.has_next:
        nav_row.append(
            InlineKeyboardButton(
                text="➡️ Next",
                callback_data=f"episodes:open:{show_id}:{season_number}:{paged.page + 1}",
            )
        )
    if nav_row:
        builder.row(*nav_row)

    builder.row(
        InlineKeyboardButton(text="🔙 Back to Seasons", callback_data=f"seasons:open:{show_id}:1"),
        InlineKeyboardButton(text="🎛 Filters", callback_data="flt:menu"),
    )
    return builder.as_markup(), paged.page, paged.total_pages, paged.items
