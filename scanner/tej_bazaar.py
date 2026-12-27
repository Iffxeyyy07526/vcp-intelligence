from __future__ import annotations

"""Hybrid free NSE/BSE EOD provider.

Historical backfill: TejHQ public adjusted Parquet (delayed by one month).
Recent sessions and universe: TejHQ keyless full-market snapshots.
The API is rate-limited, so recent dates are fetched once per exchange, not
once per symbol.
"""

import os
import tempfile
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pandas as pd
import requests

from scanner.market_data import MarketDataResult

DATASET_BASE = "https://huggingface.co/datasets/tejhq/indian-markets/resolve/main"
API_BASE = "https://api.tejhq.dev/v1"
EXCHANGES = ("NSE", "BSE")
REQUIRED_SOURCE = {"date", "symbol", "open", "high", "low", "close", "volume"}


class TejBazaarProvider:
    """Bulk historical files plus rate-limit-aware live EOD snapshots."""

    def __init__(self, timeout: int = 60, cache_dir: str | None = None, request_spacing: float = 2.1):
        self.timeout = timeout
        self.request_spacing = request_spacing
        self.cache_dir = Path(cache_dir or os.getenv("VCP_MARKET_CACHE", Path(tempfile.gettempdir()) / "vcp-tej-cache"))
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": "VCP-Intelligence/1.0 (EOD research scanner)"})
        self._frames: dict[tuple[str, int], pd.DataFrame] = {}
        self._last_api_request = 0.0

    def _get_json(self, url: str, params: dict | None = None) -> dict:
        last_error = None
        for attempt in range(3):
            wait = self.request_spacing - (time.monotonic() - self._last_api_request)
            if wait > 0:
                time.sleep(wait)
            try:
                response = self.session.get(url, params=params, timeout=self.timeout)
                self._last_api_request = time.monotonic()
                if response.status_code == 404:
                    return {"data": [], "meta": {"not_found": True}}
                if response.status_code == 429:
                    retry_after = float(response.headers.get("Retry-After", "5"))
                    time.sleep(min(max(retry_after, 1), 60))
                    last_error = RuntimeError("TejHQ API rate limit (429)")
                    continue
                if response.status_code >= 500:
                    last_error = RuntimeError(f"TejHQ API server error: {response.status_code}")
                    if attempt < 2:
                        time.sleep(2 ** attempt)
                        continue
                response.raise_for_status()
                payload = response.json()
                if not isinstance(payload, dict):
                    raise ValueError(f"Unexpected TejHQ response type: {type(payload).__name__}")
                return payload
            except requests.RequestException as exc:
                last_error = exc
                if attempt < 2:
                    time.sleep(2 ** attempt)
        raise RuntimeError(f"TejHQ API request failed after retries: {last_error}")

    @staticmethod
    def _find_trading_date(value: Any) -> str | None:
        if isinstance(value, dict):
            for key in ("trading_date", "latest_trading_date", "last_trading_date"):
                candidate = value.get(key)
                if isinstance(candidate, str):
                    try:
                        return date.fromisoformat(candidate[:10]).isoformat()
                    except ValueError:
                        pass
            for child in value.values():
                found = TejBazaarProvider._find_trading_date(child)
                if found:
                    return found
        elif isinstance(value, list):
            for child in value:
                found = TejBazaarProvider._find_trading_date(child)
                if found:
                    return found
        return None

    def latest_trading_date(self) -> date:
        status = self._get_json(f"{API_BASE}/status")
        candidate = self._find_trading_date(status)
        if not candidate:
            raise RuntimeError(f"TejHQ status did not contain a trading_date: {status}")
        return date.fromisoformat(candidate)

    def _snapshot(self, exchange: str, day: date) -> pd.DataFrame:
        payload = self._get_json(
            f"{API_BASE}/snapshot/{exchange.lower()}",
            params={"date": day.isoformat()},
        )
        rows = payload.get("data", [])
        if not isinstance(rows, list):
            raise ValueError(f"Malformed {exchange} snapshot for {day}: data is not a list")
        if not rows:
            return pd.DataFrame()
        frame = pd.DataFrame(rows)
        frame.columns = [str(c).strip().lower() for c in frame.columns]
        # TejHQ's documented snapshot schema intentionally omits a per-row
        # date: the requested trading date is supplied in the query string.
        # Accept that schema and attach the requested date to every row.
        required_snapshot = REQUIRED_SOURCE - {"date"}
        missing = required_snapshot - set(frame.columns)
        if missing:
            raise ValueError(f"{exchange} snapshot missing fields: {sorted(missing)}")
        if "date" not in frame.columns:
            frame["date"] = pd.Timestamp(day)
        else:
            parsed_dates = pd.to_datetime(frame["date"], errors="coerce").dt.normalize()
            if parsed_dates.notna().any() and (parsed_dates.dropna() != pd.Timestamp(day)).any():
                raise ValueError(f"{exchange} snapshot returned rows outside requested date {day}")
            frame["date"] = parsed_dates.fillna(pd.Timestamp(day))
        frame["date"] = pd.Series(pd.to_datetime(frame["date"].tolist(), errors="raise"), index=frame.index).dt.normalize()
        frame["symbol"] = frame["symbol"].astype(str).str.strip().str.upper()
        frame = frame.dropna(subset=["date"])
        frame = frame[frame["symbol"].ne("")]
        if "series" in frame.columns:
            allowed = {"EQ", "BE", "BZ"} if exchange.upper() == "NSE" else {"A", "B", "T"}
            frame["series"] = frame["series"].astype(str).str.upper().str.strip()
            frame = frame[frame["series"].isin(allowed)]
        return frame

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
            tmp = path.with_suffix(".parquet.part")
            try:
                with tmp.open("wb") as handle:
                    for chunk in response.iter_content(chunk_size=1024 * 1024):
                        if chunk:
                            handle.write(chunk)
                if tmp.stat().st_size < 100:
                    raise RuntimeError(f"Empty {ex.upper()} {year} Parquet file")
                tmp.replace(path)
            finally:
                tmp.unlink(missing_ok=True)
        frame = pd.read_parquet(path)
        frame.columns = [str(c).strip().lower() for c in frame.columns]
        missing = REQUIRED_SOURCE - set(frame.columns)
        if missing:
            raise ValueError(f"TejHQ {ex.upper()} {year} Parquet missing columns: {sorted(missing)}")
        frame["symbol"] = frame["symbol"].astype(str).str.strip().str.upper()
        frame["date"] = pd.to_datetime(frame["date"], errors="coerce").dt.normalize()
        frame = frame.dropna(subset=["date"])
        frame = frame[frame["symbol"].ne("")]
        frame = frame.sort_values(["symbol", "date"]).drop_duplicates(["symbol", "date"], keep="last")
        self._frames[key] = frame
        print(f"TejHQ historical {ex.upper()} {year}: {len(frame)} rows / {frame['symbol'].nunique()} symbols", flush=True)
        return frame

    @staticmethod
    def _to_ohlcv(frame: pd.DataFrame, symbol: str) -> pd.DataFrame:
        factor = pd.to_numeric(frame.get("adj_factor_cumulative", 1.0), errors="coerce")
        if not isinstance(factor, pd.Series):
            factor = pd.Series(float(factor), index=frame.index)
        factor = factor.fillna(1.0)
        close = pd.to_numeric(frame.get("adj_close", frame["close"]), errors="coerce")
        out = pd.DataFrame(index=pd.to_datetime(frame["date"]))
        out["Open"] = pd.to_numeric(frame["open"], errors="coerce").values * factor.values
        out["High"] = pd.to_numeric(frame["high"], errors="coerce").values * factor.values
        out["Low"] = pd.to_numeric(frame["low"], errors="coerce").values * factor.values
        out["Close"] = close.values
        out["Volume"] = pd.to_numeric(frame["volume"], errors="coerce").fillna(0).values
        out.index.name = "Date"
        return out.dropna(subset=["Open", "High", "Low", "Close"])

    def refresh_universe(self, output: str = "data/universe.csv", as_of: date | None = None) -> dict:
        """Use the latest API-reported trading date and its exchange snapshots."""
        latest = self.latest_trading_date()
        if as_of and latest > as_of:
            # Never use data later than a requested historical scan date.
            candidate = as_of
            while candidate.weekday() >= 5:
                candidate -= timedelta(days=1)
            latest = candidate
        frames, sources, errors = [], {}, []
        for exchange in EXCHANGES:
            try:
                snapshot = self._snapshot(exchange, latest)
                if snapshot.empty:
                    raise RuntimeError(f"Empty snapshot for {latest}")
                rows = []
                for _, row in snapshot.iterrows():
                    symbol = str(row["symbol"]).strip().upper()
                    rows.append({
                        "symbol": symbol,
                        "exchange": exchange,
                        "market_data_key": f"{exchange}:{symbol}",
                        "yahoo_ticker": f"{symbol}.NS" if exchange == "NSE" else f"{symbol}.BO",
                        "company_name": str(row.get("name") or symbol),
                        "isin": str(row.get("isin") or ""),
                        "series": str(row.get("series") or ""),
                        "segment": "Equity",
                        "source": "tejhq-keyless-snapshot",
                        "snapshot_date": latest.isoformat(),
                    })
                part = pd.DataFrame(rows).drop_duplicates(["symbol", "exchange"])
                if part.empty:
                    raise RuntimeError("Snapshot contained no symbols")
                frames.append(part)
                sources[exchange] = {"source": "TejHQ keyless snapshot", "date": latest.isoformat(), "symbols": len(part)}
                print(f"TejHQ live universe {exchange}: {len(part)} symbols at {latest}", flush=True)
            except Exception as exc:
                errors.append(f"{exchange} snapshot: {type(exc).__name__}: {exc}")
        if len(frames) != 2:
            raise RuntimeError("Both NSE and BSE snapshots are required. " + "; ".join(errors))
        result = pd.concat(frames, ignore_index=True).drop_duplicates(["symbol", "exchange"])
        path = Path(output)
        path.parent.mkdir(parents=True, exist_ok=True)
        result.to_csv(path, index=False)
        nse = int(result["exchange"].eq("NSE").sum())
        bse = int(result["exchange"].eq("BSE").sum())
        return {"path": str(path), "total": len(result), "nse": nse, "bse": bse,
                "snapshot_date": latest.isoformat(), "sources": sources, "errors": errors, "complete": nse > 0 and bse > 0}

    def download_many(self, tickers: list[str], period: str = "5y", start: str | None = None,
                      batch_size: int = 50) -> dict[str, MarketDataResult]:
        """Read historical adjusted files, then patch the delayed period via two daily snapshots."""
        requested = {}
        for key in dict.fromkeys(str(t).strip() for t in tickers if str(t).strip()):
            if ":" not in key:
                continue
            exchange, symbol = key.split(":", 1)
            exchange, symbol = exchange.upper(), symbol.strip().upper()
            if exchange in EXCHANGES and symbol:
                requested[key] = (exchange, symbol)
        if not requested:
            return {}
        start_date = pd.Timestamp(start).normalize() if start else pd.Timestamp(date.today()) - pd.DateOffset(years=5)
        latest = self.latest_trading_date()
        by_exchange = {ex: {sym for e, sym in requested.values() if e == ex} for ex in EXCHANGES}
        pieces: dict[str, list[pd.DataFrame]] = {key: [] for key in requested}
        historical_cutoffs = {}
        adjustment_factors: dict[str, float] = {}
        for exchange, symbols in by_exchange.items():
            if not symbols:
                continue
            for year in range(start_date.year, latest.year + 1):
                try:
                    hist = self._load_year(exchange, year)
                except Exception as exc:
                    print(f"Historical Parquet unavailable {exchange} {year}: {type(exc).__name__}: {exc}", flush=True)
                    continue
                subset = hist.loc[hist["symbol"].isin(symbols) & hist["date"].ge(start_date)]
                if subset.empty:
                    continue
                for symbol, group in subset.groupby("symbol"):
                    key = f"{exchange}:{symbol}"
                    if key in pieces:
                        group = group.sort_values("date")
                        factor_values = group["adj_factor_cumulative"] if "adj_factor_cumulative" in group.columns else pd.Series(1.0, index=group.index)
                        factor = pd.to_numeric(factor_values, errors="coerce").iloc[-1]
                        adjustment_factors[key] = float(factor) if pd.notna(factor) else 1.0
                        pieces[key].append(self._to_ohlcv(group, symbol))
                max_date = hist["date"].max()
                historical_cutoffs[exchange] = max(max_date, historical_cutoffs.get(exchange, pd.Timestamp.min))

        # Snapshots fill the dataset's one-to-two-month publication lag with only
        # two requests per trading date, rather than one request per symbol.
        first_missing = min(
            (pd.Timestamp(value).date() + timedelta(days=1) for value in historical_cutoffs.values()),
            default=latest - timedelta(days=60),
        )
        if first_missing <= latest:
            day = first_missing
            while day <= latest:
                if day.weekday() < 5:
                    for exchange in EXCHANGES:
                        symbols = by_exchange[exchange]
                        if not symbols:
                            continue
                        try:
                            snap = self._snapshot(exchange, day)
                            if snap.empty:
                                continue
                            snap = snap.loc[snap["symbol"].isin(symbols)]
                            for symbol, group in snap.groupby("symbol"):
                                key = f"{exchange}:{symbol}"
                                if key in pieces:
                                    # Keep recent raw bhavcopy rows on the same
                                    # adjusted-price basis as the historical file.
                                    factor = adjustment_factors.get(key, 1.0)
                                    group = group.copy()
                                    group["adj_factor_cumulative"] = factor
                                    group["adj_close"] = pd.to_numeric(group["close"], errors="coerce") * factor
                                    pieces[key].append(self._to_ohlcv(group, symbol))
                        except Exception as exc:
                            print(f"Recent snapshot unavailable {exchange} {day}: {type(exc).__name__}: {exc}", flush=True)
                day += timedelta(days=1)

        output = {}
        downloaded_at = datetime.utcnow().replace(microsecond=0).isoformat() + "+00:00"
        for key, groups in pieces.items():
            if not groups:
                continue
            frame = pd.concat(groups).sort_index()
            frame = frame[~frame.index.duplicated(keep="last")]
            frame = frame.loc[frame.index >= start_date]
            frame = frame[["Open", "High", "Low", "Close", "Volume"]]
            if not frame.empty:
                output[key] = MarketDataResult(ticker=key, frame=frame, provider="tejhq-hybrid-eod", downloaded_at=downloaded_at)
        print(f"TejHQ hybrid data: requested={len(requested)}, received={len(output)}, missing={len(requested)-len(output)}, latest={latest}", flush=True)
        return output
