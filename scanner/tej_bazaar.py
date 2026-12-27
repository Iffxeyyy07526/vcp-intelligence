from __future__ import annotations

"""Free end-of-day NSE/BSE data adapter for TejHQ's published Tej Bazaar dataset.

The dataset is sourced from official exchange bhavcopy files and published as
yearly adjusted Parquet files on Hugging Face. This adapter downloads each
exchange/year file once, then fans it out locally to all requested symbols.
"""

import os
import tempfile
from datetime import date, datetime
from io import BytesIO
from pathlib import Path
from typing import Iterable

import pandas as pd
import requests

from scanner.market_data import MarketDataResult

DATASET_BASE = "https://huggingface.co/datasets/tejhq/indian-markets/resolve/main"
EXCHANGES = ("NSE", "BSE")
REQUIRED_SOURCE = {"date", "symbol", "open", "high", "low", "close", "volume"}


class TejBazaarProvider:
    """Bulk EOD provider. One parquet download per exchange/year, not per ticker."""

    def __init__(self, timeout: int = 120, cache_dir: str | None = None):
        self.timeout = timeout
        self.cache_dir = Path(cache_dir or os.getenv("VCP_MARKET_CACHE", Path(tempfile.gettempdir()) / "vcp-tej-cache"))
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "VCP-Intelligence/1.0 (EOD research scanner)"})
        self._frames: dict[tuple[str, int], pd.DataFrame] = {}

    def _year_url(self, exchange: str, year: int) -> str:
        ex = exchange.lower()
        return f"{DATASET_BASE}/prices_adjusted/{ex}_{year}.parquet?download=true"

    def _load_year(self, exchange: str, year: int) -> pd.DataFrame:
        key = (exchange.upper(), int(year))
        if key in self._frames:
            return self._frames[key]
        ex = key[0].lower()
        path = self.cache_dir / f"{ex}_{year}_adjusted.parquet"
        if not path.exists() or path.stat().st_size < 100:
            response = self.session.get(self._year_url(ex, year), timeout=self.timeout, stream=True)
            response.raise_for_status()
            with path.open("wb") as handle:
                for chunk in response.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        handle.write(chunk)
            if path.stat().st_size < 100:
                path.unlink(missing_ok=True)
                raise RuntimeError(f"Tej Bazaar returned an empty {ex.upper()} {year} Parquet file")
        try:
            frame = pd.read_parquet(path)
        except Exception:
            path.unlink(missing_ok=True)
            raise
        frame.columns = [str(c).strip().lower() for c in frame.columns]
        missing = REQUIRED_SOURCE - set(frame.columns)
        if missing:
            raise ValueError(f"Tej Bazaar {ex.upper()} {year} missing columns: {sorted(missing)}")
        frame["symbol"] = frame["symbol"].astype(str).str.strip().str.upper()
        frame["date"] = pd.to_datetime(frame["date"], errors="coerce").dt.tz_localize(None).dt.normalize()
        frame = frame.dropna(subset=["date", "symbol"])
        frame = frame[frame["symbol"].ne("")]
        frame = frame.sort_values(["symbol", "date"]).drop_duplicates(["symbol", "date"], keep="last")
        self._frames[key] = frame
        print(
            f"Tej Bazaar loaded {ex.upper()} {year}: {len(frame)} rows, "
            f"{frame['symbol'].nunique()} symbols",
            flush=True,
        )
        return frame

    @staticmethod
    def _normalise_symbol(value: object) -> str:
        return str(value or "").strip().upper()

    def refresh_universe(self, output: str = "data/universe.csv", as_of: date | None = None) -> dict:
        """Build the scan universe from the latest available exchange EOD snapshot."""
        current_year = (as_of or date.today()).year
        frames = []
        sources = {}
        errors = []
        for exchange in EXCHANGES:
            try:
                frame = self._load_year(exchange, current_year)
                if frame.empty:
                    raise RuntimeError("latest-year dataset is empty")
                latest = frame["date"].max()
                snapshot = frame.loc[frame["date"].eq(latest)].copy()
                if snapshot.empty:
                    raise RuntimeError("no rows in latest EOD snapshot")
                name_col = "name" if "name" in snapshot.columns else None
                isin_col = "isin" if "isin" in snapshot.columns else None
                rows = []
                for _, row in snapshot.iterrows():
                    symbol = self._normalise_symbol(row["symbol"])
                    if not symbol:
                        continue
                    name = str(row[name_col]).strip() if name_col and pd.notna(row[name_col]) else symbol
                    isin = str(row[isin_col]).strip() if isin_col and pd.notna(row[isin_col]) else ""
                    rows.append({
                        "symbol": symbol,
                        "exchange": exchange,
                        "market_data_key": f"{exchange}:{symbol}",
                        "yahoo_ticker": f"{symbol}.NS" if exchange == "NSE" else f"{symbol}.BO",
                        "company_name": name or symbol,
                        "isin": isin,
                        "series": str(row.get("series", "")),
                        "segment": "Equity",
                        "source": "tejhq/indian-markets",
                        "snapshot_date": latest.date().isoformat(),
                    })
                part = pd.DataFrame(rows).drop_duplicates(["symbol", "exchange"])
                if part.empty:
                    raise RuntimeError("latest EOD snapshot produced no symbols")
                frames.append(part)
                sources[exchange] = {"dataset": "tejhq/indian-markets", "snapshot_date": latest.date().isoformat(), "rows": len(part)}
                print(f"Tej Bazaar universe {exchange}: {len(part)} symbols at {latest.date()}", flush=True)
            except Exception as exc:
                errors.append(f"{exchange} Tej Bazaar universe: {type(exc).__name__}: {exc}")
        if not frames:
            raise RuntimeError("Tej Bazaar could not produce an NSE/BSE universe: " + "; ".join(errors))
        result = pd.concat(frames, ignore_index=True).drop_duplicates(["symbol", "exchange"])
        result = result.sort_values(["exchange", "symbol"]).reset_index(drop=True)
        path = Path(output)
        path.parent.mkdir(parents=True, exist_ok=True)
        result.to_csv(path, index=False)
        nse = int(result["exchange"].eq("NSE").sum())
        bse = int(result["exchange"].eq("BSE").sum())
        return {
            "path": str(path), "total": len(result), "nse": nse, "bse": bse,
            "sources": sources, "errors": errors,
            "complete": not errors and nse > 0 and bse > 0,
        }

    def download_many(
        self,
        tickers: list[str],
        period: str = "5y",
        start: str | None = None,
        batch_size: int = 50,
    ) -> dict[str, MarketDataResult]:
        """Return requested symbol histories from bulk yearly Parquet files."""
        requested: dict[str, tuple[str, str]] = {}
        for key in dict.fromkeys(str(t).strip() for t in tickers if str(t).strip()):
            if ":" not in key:
                continue
            exchange, symbol = key.split(":", 1)
            exchange = exchange.upper()
            symbol = self._normalise_symbol(symbol)
            if exchange in EXCHANGES and symbol:
                requested[key] = (exchange, symbol)
        if not requested:
            return {}
        start_date = pd.Timestamp(start).normalize() if start else pd.Timestamp(date.today()) - pd.DateOffset(years=5)
        end_date = pd.Timestamp.now(tz="Asia/Kolkata").tz_localize(None).normalize()
        years = range(start_date.year, end_date.year + 1)
        by_exchange: dict[str, set[str]] = {}
        for exchange, symbol in requested.values():
            by_exchange.setdefault(exchange, set()).add(symbol)
        pieces: dict[str, list[pd.DataFrame]] = {key: [] for key in requested}
        for exchange, symbols in by_exchange.items():
            for year in years:
                try:
                    year_frame = self._load_year(exchange, year)
                except Exception as exc:
                    print(f"Tej Bazaar file unavailable {exchange} {year}: {type(exc).__name__}: {exc}", flush=True)
                    continue
                subset = year_frame.loc[
                    year_frame["symbol"].isin(symbols)
                    & year_frame["date"].ge(start_date)
                    & year_frame["date"].le(end_date)
                ]
                if subset.empty:
                    continue
                factor = pd.to_numeric(
                    subset.get("adj_factor_cumulative", pd.Series(1.0, index=subset.index)),
                    errors="coerce",
                ).fillna(1.0)
                close = pd.to_numeric(subset.get("adj_close", subset["close"]), errors="coerce")
                part = pd.DataFrame({
                    "Date": subset["date"].values,
                    "Open": pd.to_numeric(subset["open"], errors="coerce").values * factor.values,
                    "High": pd.to_numeric(subset["high"], errors="coerce").values * factor.values,
                    "Low": pd.to_numeric(subset["low"], errors="coerce").values * factor.values,
                    "Close": close.values,
                    "Volume": pd.to_numeric(subset["volume"], errors="coerce").fillna(0).values,
                    "_symbol": subset["symbol"].values,
                }).dropna(subset=["Open", "High", "Low", "Close"])
                for symbol, group in part.groupby("_symbol"):
                    key = f"{exchange}:{symbol}"
                    if key in pieces:
                        pieces[key].append(group.drop(columns=["_symbol"]).set_index("Date"))
        output = {}
        downloaded_at = pd.Timestamp.now(tz="UTC").isoformat()
        for key, groups in pieces.items():
            if not groups:
                continue
            frame = pd.concat(groups).sort_index()
            frame = frame[~frame.index.duplicated(keep="last")]
            frame = frame[["Open", "High", "Low", "Close", "Volume"]]
            if not frame.empty:
                output[key] = MarketDataResult(
                    ticker=key,
                    frame=frame,
                    provider="tej-bazaar",
                    downloaded_at=downloaded_at,
                )
        print(
            f"Tej Bazaar market data: requested={len(requested)}, "
            f"received={len(output)}, missing={len(requested) - len(output)}",
            flush=True,
        )
        return output
