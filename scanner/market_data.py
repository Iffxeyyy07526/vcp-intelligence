from __future__ import annotations
import os, random, time
from dataclasses import dataclass
from datetime import date
import pandas as pd

REQUIRED = ["Open", "High", "Low", "Close", "Volume"]

@dataclass
class MarketDataResult:
    ticker: str
    frame: pd.DataFrame
    provider: str = "yfinance"
    downloaded_at: str = ""

class MarketDataProvider:
    def download_daily(self, ticker: str, period: str = "5y", start: str | None = None) -> MarketDataResult:
        raise NotImplementedError

class YahooFinanceProvider(MarketDataProvider):
    def __init__(self, retries: int = 2, base_delay: float = 1.0):
        self.retries, self.base_delay = retries, base_delay

    def download_daily(self, ticker: str, period: str = "5y", start: str | None = None) -> MarketDataResult:
        last_error = None
        for attempt in range(self.retries):
            try:
                import yfinance as yf
                kwargs={"start":start} if start else {"period":period}
                frame = yf.download(ticker, **kwargs, interval="1d", auto_adjust=False,
                                    actions=True, progress=False, threads=False, timeout=30)
                if frame is None or frame.empty:
                    raise ValueError("Yahoo returned no rows")
                if isinstance(frame.columns, pd.MultiIndex):
                    frame.columns = frame.columns.get_level_values(0)
                frame = frame.rename(columns={str(c): str(c).title() for c in frame.columns})
                missing = [c for c in REQUIRED if c not in frame.columns]
                if missing:
                    raise ValueError(f"Missing OHLCV columns: {missing}")
                frame = frame[REQUIRED].copy()
                frame.index = pd.to_datetime(frame.index).tz_localize(None).normalize()
                frame = frame[~frame.index.duplicated(keep="last")].sort_index()
                for col in REQUIRED:
                    frame[col] = pd.to_numeric(frame[col], errors="coerce")
                frame = frame.dropna(subset=["Open", "High", "Low", "Close"])
                frame = frame[(frame["High"] >= frame[["Open", "Low", "Close"]].max(axis=1)) &
                              (frame["Low"] <= frame[["Open", "High", "Close"]].min(axis=1))]
                if frame.empty:
                    raise ValueError("No valid OHLCV rows after validation")
                return MarketDataResult(ticker, frame, downloaded_at=pd.Timestamp.now(tz="UTC").isoformat())
            except Exception as exc:
                last_error = exc
                if attempt + 1 < self.retries:
                    time.sleep(self.base_delay * (2 ** attempt) + random.uniform(0, .4))
        raise RuntimeError(f"Failed to download {ticker}: {last_error}")

    def download_many(self, tickers: list[str], period: str = "5y", start: str | None = None, batch_size: int = 50) -> dict[str, MarketDataResult]:
        """Bulk download tickers in bounded batches; missing symbols are omitted for explicit per-symbol failure handling."""
        import yfinance as yf
        output={}; tickers=list(dict.fromkeys(t for t in tickers if t))
        for offset in range(0,len(tickers),batch_size):
            if offset: time.sleep(self.base_delay + random.uniform(0,0.5))
            batch=tickers[offset:offset+batch_size]; last_error=None
            batch_number=offset//batch_size+1
            total_batches=(len(tickers)+batch_size-1)//batch_size
            print(f"Yahoo Finance batch {batch_number}/{total_batches}: requesting {len(batch)} tickers", flush=True)
            for attempt in range(self.retries):
                try:
                    kwargs={"start":start} if start else {"period":period}
                    raw=yf.download(batch,**kwargs,interval="1d",auto_adjust=False,actions=True,
                      progress=False,threads=False,timeout=25,group_by="ticker")
                    if raw is None or raw.empty: raise ValueError("Yahoo returned an empty bulk response")
                    for ticker in batch:
                        try:
                            if isinstance(raw.columns,pd.MultiIndex):
                                if ticker in raw.columns.get_level_values(0): part=raw[ticker].copy()
                                elif ticker in raw.columns.get_level_values(1): part=raw.xs(ticker,axis=1,level=1).copy()
                                else: continue
                            elif len(batch)==1: part=raw.copy()
                            else: continue
                            part=part.rename(columns={str(c):str(c).title() for c in part.columns})
                            if not set(REQUIRED).issubset(part.columns): continue
                            part=part[REQUIRED].copy(); part.index=pd.to_datetime(part.index).tz_localize(None).normalize()
                            part=part[~part.index.duplicated(keep="last")].sort_index()
                            for col in REQUIRED: part[col]=pd.to_numeric(part[col],errors="coerce")
                            part=part.dropna(subset=["Open","High","Low","Close"])
                            part=part[(part.High>=part[["Open","Low","Close"]].max(axis=1))&(part.Low<=part[["Open","High","Close"]].min(axis=1))]
                            if not part.empty: output[ticker]=MarketDataResult(ticker,part,downloaded_at=pd.Timestamp.now(tz="UTC").isoformat())
                        except Exception: continue
                    print(f"Yahoo Finance batch {batch_number}/{total_batches}: received {sum(1 for t in batch if t in output)}/{len(batch)} tickers", flush=True)
                    break
                except Exception as exc:
                    last_error=exc
                    print(f"Yahoo Finance batch {batch_number}/{total_batches} attempt {attempt+1} failed: {type(exc).__name__}", flush=True)
                    if attempt+1<self.retries: time.sleep(self.base_delay*(2**attempt)+random.uniform(0,.5))
            else:
                # Leave all symbols in this batch absent; caller persists a clear failure for each.
                continue
        return output

def download_daily(yahoo_ticker: str, period: str = "5y", start: str | None = None) -> pd.DataFrame:
    return YahooFinanceProvider().download_daily(yahoo_ticker, period, start).frame

def completed_daily_bars(frame: pd.DataFrame, as_of: date | None = None) -> pd.DataFrame:
    """Exclude the current IST date: at 09:30 its daily candle is incomplete."""
    if frame is None or frame.empty:
        return frame.copy() if frame is not None else pd.DataFrame()
    cutoff = pd.Timestamp(as_of or pd.Timestamp.now(tz="Asia/Kolkata").date())
    idx = pd.to_datetime(frame.index).tz_localize(None).normalize()
    out = frame.copy(); out.index = idx
    return out.loc[out.index < cutoff].sort_index()
