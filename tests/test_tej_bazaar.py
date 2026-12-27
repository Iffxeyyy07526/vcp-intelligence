import pandas as pd
from datetime import date

from scanner.tej_bazaar import TejBazaarProvider


def _sample(exchange='NSE'):
    return pd.DataFrame({
        "date": pd.to_datetime(["2026-12-23", "2026-12-24"]),
        "symbol": ["ABC", "ABC"],
        "name": ["ABC Limited", "ABC Limited"],
        "isin": ["INE000A01000", "INE000A01000"],
        "series": ["EQ", "EQ"] if exchange == "NSE" else ["A", "A"],
        "open": [100.0, 102.0],
        "high": [105.0, 107.0],
        "low": [99.0, 101.0],
        "close": [104.0, 106.0],
        "adj_factor_cumulative": [0.5, 0.5],
        "adj_close": [52.0, 53.0],
        "volume": [10000, 12000],
    })


def test_tej_provider_builds_universe_from_live_exchange_snapshots(tmp_path, monkeypatch):
    provider = TejBazaarProvider(cache_dir=str(tmp_path), request_spacing=0)
    monkeypatch.setattr(provider, "latest_trading_date", lambda: date(2026, 12, 24))
    monkeypatch.setattr(provider, "_snapshot", lambda exchange, day: _sample(exchange))
    result = provider.refresh_universe(str(tmp_path / "universe.csv"))
    frame = pd.read_csv(tmp_path / "universe.csv")
    assert result["complete"] is True
    assert result["snapshot_date"] == "2026-12-24"
    assert result["nse"] == 1 and result["bse"] == 1
    assert set(frame["market_data_key"]) == {"NSE:ABC", "BSE:ABC"}


def test_tej_provider_returns_adjusted_historical_ohlcv(tmp_path, monkeypatch):
    provider = TejBazaarProvider(cache_dir=str(tmp_path), request_spacing=0)
    monkeypatch.setattr(provider, "latest_trading_date", lambda: date(2026, 12, 24))
    monkeypatch.setattr(provider, "_load_year", lambda exchange, year: _sample(exchange))
    data = provider.download_many(
        ["NSE:ABC", "BSE:ABC", "NSE:MISSING"],
        start="2026-12-01",
    )
    assert set(data) == {"NSE:ABC", "BSE:ABC"}
    row = data["NSE:ABC"].frame.iloc[-1]
    assert row["Open"] == 51.0
    assert row["High"] == 53.5
    assert row["Low"] == 50.5
    assert row["Close"] == 53.0
    assert row["Volume"] == 12000
    assert data["NSE:ABC"].provider == "tejhq-hybrid-eod"
