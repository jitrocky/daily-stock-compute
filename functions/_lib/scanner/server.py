"""Shared helpers for the daily scan.

Quote bars come only from the guanlan history library (history_source.py).
This module intentionally contains no Yahoo/Nasdaq or other quote fetching:
symbols missing from the history library are skipped, never backfilled.
"""
import re
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def validate_symbol(symbol):
    symbol = symbol.strip().upper()
    if not re.fullmatch(r'[A-Z0-9][A-Z0-9.-]{0,29}', symbol) or symbol.isdigit():
        raise ValueError('股票代码无效；例如 AAPL、0700.HK、600519.SS、7203.T；纯数字代码须选择市场')
    return symbol


def eastern(now):
    try:
        return now.astimezone(ZoneInfo('America/New_York'))
    except ZoneInfoNotFoundError:
        # Windows may not ship the IANA database. US/Canada DST since 2007.
        march = datetime(now.year, 3, 8, 7, tzinfo=timezone.utc)
        start = march + timedelta(days=(6 - march.weekday()) % 7)
        november = datetime(now.year, 11, 1, 6, tzinfo=timezone.utc)
        end = november + timedelta(days=(6 - november.weekday()) % 7)
        offset = -4 if start <= now < end else -5
        return now.astimezone(timezone(timedelta(hours=offset)))
