from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import pandas as pd

REQUIRED = ["Open", "High", "Low", "Close", "Volume"]
DEFAULT_PROVIDER = "tejhq-hybrid-eod"


@dataclass
class MarketDataResult:
    ticker: str
    frame: pd.DataFrame
    provider: str = DEFAULT_PROVIDER
    downloaded_at: str = ""


def completed_daily_bars(frame: pd.DataFrame, as_of: date | None = None) -> pd.DataFrame:
    """Exclude the current IST date: at 09:30 its daily candle is incomplete."""
    if frame is None or frame.empty:
        return frame.copy() if frame is not None else pd.DataFrame()
    cutoff = pd.Timestamp(as_of or pd.Timestamp.now(tz="Asia/Kolkata").date())
    idx = pd.to_datetime(frame.index).tz_localize(None).normalize()
    out = frame.copy()
    out.index = idx
    return out.loc[out.index < cutoff].sort_index()
