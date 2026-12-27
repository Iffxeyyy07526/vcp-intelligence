import pandas as pd
from scanner import universe
from scanner.universe import refresh_universe


def test_universe_refresh_maps_nse_and_bse_symbols(tmp_path, monkeypatch):
    def fake_read(url, session=None):
        if "nse-main" in url:
            return pd.DataFrame({"SYMBOL": ["ABC", "XYZ"], "NAME OF COMPANY": ["ABC Ltd", "XYZ Ltd"], "SERIES": ["EQ", "SM"]})
        if "nse-sme" in url:
            return pd.DataFrame({"SYMBOL": ["SMECO"], "NAME OF COMPANY": ["SME Co"], "SERIES": ["SM"]})
        return pd.DataFrame()

    monkeypatch.setattr(universe, "NSE_MAIN_URLS", ("nse-main",))
    monkeypatch.setattr(universe, "NSE_SME_URLS", ("nse-sme",))
    monkeypatch.setattr(universe, "_read_csv_url", fake_read)
    monkeypatch.setattr(universe, "_fetch_bse", lambda session: (
        pd.DataFrame([{"symbol": "500001", "exchange": "BSE", "yahoo_ticker": "500001.BO", "company_name": "BSE One", "segment": "Equity", "source": "bse-api"}]),
        "bse-api",
    ))
    monkeypatch.delenv("NSE_EQUITY_CSV_URL", raising=False)
    monkeypatch.delenv("BSE_EQUITY_CSV_URL", raising=False)
    path = tmp_path / "universe.csv"
    result = refresh_universe(str(path))
    rows = pd.read_csv(path)
    assert result["nse"] == 3 and result["bse"] == 1
    assert set(rows.yahoo_ticker) == {"ABC.NS", "XYZ.NS", "SMECO.NS", "500001.BO"}
    assert result["complete"] is True


def test_universe_refresh_reports_partial_source_failure(tmp_path, monkeypatch):
    monkeypatch.setattr(universe, "NSE_MAIN_URLS", ("bad-nse",))
    monkeypatch.setattr(universe, "NSE_SME_URLS", ("bad-sme",))
    monkeypatch.setattr(universe, "_fetch_nse", lambda *args: (_ for _ in ()).throw(RuntimeError("NSE unavailable")))
    monkeypatch.setattr(universe, "_fetch_bse", lambda session: (
        pd.DataFrame([{"symbol": "500001", "exchange": "BSE", "yahoo_ticker": "500001.BO", "company_name": "BSE One", "segment": "Equity", "source": "bse-api"}]),
        "bse-api",
    ))
    monkeypatch.delenv("NSE_EQUITY_CSV_URL", raising=False)
    monkeypatch.delenv("BSE_EQUITY_CSV_URL", raising=False)
    result = refresh_universe(str(tmp_path / "universe.csv"))
    assert result["bse"] == 1
    assert result["complete"] is False
    assert result["errors"]
