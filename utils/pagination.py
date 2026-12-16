"""Dynamic pagination utilities for results, seasons, episodes, and filters."""

from dataclasses import dataclass
from typing import Generic, List, Sequence, TypeVar

T = TypeVar("T")


@dataclass(frozen=True)
class PageResult(Generic[T]):
    items: List[T]
    page: int
    total_pages: int
    total_items: int
    page_size: int
    has_prev: bool
    has_next: bool
    start_index: int
    end_index: int


def paginate_sequence(items: Sequence[T], page: int = 1, page_size: int = 20) -> PageResult[T]:
    """Paginate any sequence dynamically without hardcoded upper limits."""
    total_items = len(items)
    if page_size <= 0:
        page_size = 20
    total_pages = max(1, (total_items + page_size - 1) // page_size)
    current_page = max(1, min(page, total_pages))
    start = (current_page - 1) * page_size
    end = min(start + page_size, total_items)
    sliced = list(items[start:end])
    return PageResult(
        items=sliced,
        page=current_page,
        total_pages=total_pages,
        total_items=total_items,
        page_size=page_size,
        has_prev=current_page > 1,
        has_next=current_page < total_pages,
        start_index=start,
        end_index=end,
    )


def compute_range_label(items: Sequence[int], prefix: str = "") -> str:
    """Format a range label like '1–20' or '21–40' from actual numbers."""
    if not items:
        return ""
    if len(items) == 1:
        return f"{prefix}{items[0]}".strip()
    return f"{prefix}{items[0]}–{items[-1]}".strip()
