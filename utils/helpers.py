"""Formatting and general helper utilities."""

import html
from datetime import datetime, timezone
from typing import Optional


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def escape_html(text: Optional[str]) -> str:
    if not text:
        return ""
    return html.escape(str(text), quote=False)


def format_file_size(size_bytes: Optional[int]) -> str:
    if not size_bytes or size_bytes <= 0:
        return "Unknown"
    units = ["B", "KB", "MB", "GB", "TB"]
    value = float(size_bytes)
    idx = 0
    while value >= 1024.0 and idx < len(units) - 1:
        value /= 1024.0
        idx += 1
    if idx <= 1:
        return f"{int(round(value))} {units[idx]}"
    return f"{value:.2f} {units[idx]}".rstrip("0").rstrip(".")


def format_date(dt: Optional[datetime]) -> str:
    if not dt:
        return "N/A"
    if isinstance(dt, str):
        return dt
    return dt.strftime("%Y-%m-%d")


def format_datetime(dt: Optional[datetime]) -> str:
    if not dt:
        return "N/A"
    if isinstance(dt, str):
        return dt
    return dt.strftime("%Y-%m-%d %H:%M UTC")


def file_size_bucket(size_bytes: Optional[int]) -> str:
    """Map byte size to filter bucket key."""
    if not size_bytes or size_bytes <= 0:
        return "unknown"
    mb = size_bytes / (1024 * 1024)
    if mb < 300:
        return "lt_300mb"
    if mb < 700:
        return "300_700mb"
    if mb < 1536:
        return "700mb_1_5gb"
    if mb < 3072:
        return "1_5_3gb"
    return "gt_3gb"


FILE_SIZE_LABELS = {
    "lt_300mb": "Below 300 MB",
    "300_700mb": "300 MB–700 MB",
    "700mb_1_5gb": "700 MB–1.5 GB",
    "1_5_3gb": "1.5 GB–3 GB",
    "gt_3gb": "Above 3 GB",
}
