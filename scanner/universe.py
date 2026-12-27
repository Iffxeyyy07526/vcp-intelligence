from __future__ import annotations

import io
import os
import re
import zipfile
from typing import Any

import pandas as pd
import requests

# Public exchange security masters. BSE's endpoint is an undocumented public
# endpoint and may change or throttle automated clients; failures are surfaced.
NSE_MAIN_URLS = (
    "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv",
    "https://archives.nseindia.com/content/equities/EQUITY_L.csv",
)
NSE_SME_URLS = (
    "https://nsearchives.nseindia.com/emerge/corporates/content/SME_EQUITY_L.csv",
    "https://archives.nseindia.com/emerge/corporates/content/SME_EQUITY_L.csv",
)
BSE_API_URL = (
    "https://api.bseindia.com/BseIndiaAPI/api/ListofScripData/w"
    "?Group=&Scripcode=&industry=&segment=Equity&status=Active"
)
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json,text/csv,text/plain,*/*",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.nseindia.com/",
}


def _clean(value: Any) -> str:
    if pd.isna(value):
        return ""
    value = str(value).strip()
    return "" if value.lower() in {"nan", "none", "null"} else value


def _read_csv_url(url: str, session: requests.Session | None = None) -> pd.DataFrame:
    client = session or requests.Session()
    response = client.get(url, headers=HEADERS, timeout=45)
    response.raise_for_status()
    content = response.content
    if len(content) < 100 or content.lstrip().startswith(b"<"):
        raise ValueError(f"Expected a non-empty CSV, received HTML/empty content from {url}")
    stream = io.BytesIO(content)
    if zipfile.is_zipfile(stream):
        stream.seek(0)
        with zipfile.ZipFile(stream) as archive:
            candidates = [n for n in archive.namelist() if n.lower().endswith((".csv", ".txt"))]
            if not candidates:
                raise ValueError(f"ZIP from {url} contains no CSV/TXT file")
            with archive.open(candidates[0]) as handle:
                frame = pd.read_csv(handle, dtype=str).fillna("")
    else:
        frame = pd.read_csv(io.BytesIO(content), dtype=str).fillna("")
    frame.columns = [str(c).replace("\ufeff", "").strip() for c in frame.columns]
    if frame.empty:
        raise ValueError(f"Downloaded empty security master from {url}")
    return frame


def _first_column(frame: pd.DataFrame, candidates: tuple[str, ...], required: bool = True):
    exact = {str(c).strip().upper(): c for c in frame.columns}
    for candidate in candidates:
        if candidate.upper() in exact:
            return exact[candidate.upper()]
    for column in frame.columns:
        if any(candidate.upper() in str(column).upper() for candidate in candidates):
            return column
    if required:
        raise ValueError(f"Missing expected columns {candidates}; received {list(frame.columns)}")
    return None


def _fetch_nse(session: requests.Session, urls: tuple[str, ...], segment: str) -> tuple[pd.DataFrame, str]:
    last_error = None
    for url in urls:
        try:
            frame = _read_csv_url(url, session)
            symbol_col = _first_column(frame, ("SYMBOL",))
            name_col = _first_column(frame, ("NAME OF COMPANY", "COMPANY NAME", "NAME"))
            series_col = _first_column(frame, ("SERIES",), required=False)
            isin_col = _first_column(frame, ("ISIN NUMBER", "ISIN"), required=False)
            if series_col:
                frame = frame[frame[series_col].map(_clean).str.upper().isin({"EQ", "BE", "SM", "ST", "SZ", "BZ"})]
            rows = []
            for _, row in frame.iterrows():
                symbol = _clean(row[symbol_col]).upper()
                name = _clean(row[name_col])
                if not symbol or not name:
                    continue
                rows.append({
                    "symbol": symbol,
                    "exchange": "NSE",
                    "yahoo_ticker": f"{symbol}.NS",
                    "company_name": name,
                    "series": _clean(row[series_col]) if series_col else "",
                    "isin": _clean(row[isin_col]) if isin_col else "",
                    "segment": segment,
                    "source": url,
                })
            result = pd.DataFrame(rows)
            if result.empty:
                raise ValueError(f"No eligible NSE symbols found in {url}")
            return result, url
        except Exception as exc:
            last_error = exc
    raise RuntimeError(f"All NSE {segment} sources failed: {last_error}")


def _fetch_bse(session: requests.Session) -> tuple[pd.DataFrame, str]:
    # BSE's API is frequently WAF-blocked from hosted CI runners. Try it first,
    # then use a public CSV mirror as a clearly identified fallback.
    try:
        session.get("https://www.bseindia.com/", headers=HEADERS, timeout=15)
        headers = dict(HEADERS)
        headers.update({"Accept": "application/json, text/plain, */*", "Referer": "https://www.bseindia.com/"})
        response = session.get(BSE_API_URL, headers=headers, timeout=20)
        response.raise_for_status()
        payload = response.json()
        if not isinstance(payload, list) or not payload:
            raise ValueError("BSE active-equity endpoint returned an empty or unexpected response")
        frame = pd.DataFrame(payload)
        code_col = _first_column(frame, ("SCRIP_CD", "SCRIP_CODE", "SCRIPCODE"))
        name_col = _first_column(frame, ("ISSUER_NAME", "SCRIP_NAME", "SECURITY_NAME", "NAME"))
        symbol_col = _first_column(frame, ("SCRIP_ID", "SCRIPID", "SYMBOL"), required=False)
        group_col = _first_column(frame, ("GROUP",), required=False)
        isin_col = _first_column(frame, ("ISIN_NUMBER", "ISIN"), required=False)
        rows = []
        for _, row in frame.iterrows():
            code = re.sub(r"\.0$", "", _clean(row[code_col]))
            code = "".join(ch for ch in code if ch.isdigit())
            name = _clean(row[name_col])
            if code and name:
                rows.append({"symbol":code,"exchange":"BSE","yahoo_ticker":f"{code}.BO","company_name":name,"series":_clean(row[group_col]) if group_col else "","isin":_clean(row[isin_col]) if isin_col else "","segment":"Equity","source":BSE_API_URL,"exchange_symbol":_clean(row[symbol_col]) if symbol_col else ""})
        result = pd.DataFrame(rows)
        if not result.empty:
            return result, BSE_API_URL
        raise ValueError("BSE API returned no usable active equity securities")
    except Exception as api_error:
        mirror_url = "https://raw.githubusercontent.com/RuchiTanmay/bseindia/main/bseindia/bse_security_list.csv"
        print(f"BSE API unavailable ({type(api_error).__name__}); trying CSV fallback", flush=True)
        frame = _read_csv_url(mirror_url, session)
        code_col = _first_column(frame, ("security_code", "scrip_code", "code"))
        name_col = _first_column(frame, ("security_name", "scrip_name", "name"))
        symbol_col = _first_column(frame, ("symbol", "scrip_id"), required=False)
        group_col = _first_column(frame, ("security_group", "group"), required=False)
        isin_col = _first_column(frame, ("isin", "isin_code"), required=False)
        rows = []
        for _, row in frame.iterrows():
            code = re.sub(r"\.0$", "", _clean(row[code_col]))
            code = "".join(ch for ch in code if ch.isdigit())
            name = _clean(row[name_col])
            if code and name:
                rows.append({"symbol":code,"exchange":"BSE","yahoo_ticker":f"{code}.BO","company_name":name,"series":_clean(row[group_col]) if group_col else "","isin":_clean(row[isin_col]) if isin_col else "","segment":"Equity","source":mirror_url,"exchange_symbol":_clean(row[symbol_col]) if symbol_col else ""})
        result = pd.DataFrame(rows)
        if result.empty:
            raise RuntimeError(f"BSE API and CSV fallback both failed; API error: {api_error}")

        # The community mirror can contain stale/incomplete records. Keep only
        # well-formed BSE equity identifiers with an Indian equity ISIN and a
        # populated security group. This is a data-quality gate, not proof that
        # The retained BSE records have validated scrip codes, ISINs and security groups.
        before_filter = len(result)
        result["symbol"] = result["symbol"].astype(str).str.strip()
        result["isin"] = result["isin"].astype(str).str.strip().str.upper()
        result["series"] = result["series"].astype(str).str.strip().str.upper()
        valid_code = result["symbol"].str.fullmatch(r"\d{6}", na=False)
        valid_isin = result["isin"].str.fullmatch(r"INE[A-Z0-9]{9}", na=False)
        valid_group = result["series"].str.len().gt(0)
        result = result[valid_code & valid_isin & valid_group].copy()
        result = result.drop_duplicates(subset=["symbol"], keep="first")
        print(
            f"BSE CSV quality filter: retained {len(result)}/{before_filter} "
            "rows with 6-digit scrip code, valid ISIN and security group",
            flush=True,
        )
        if result.empty:
            raise RuntimeError(
                "BSE CSV fallback contained no rows passing code/ISIN/group validation; "
                f"original API error: {api_error}"
            )
        return result, mirror_url

def refresh_universe(output: str = "data/universe.csv") -> dict:
    """Refresh NSE main-board + SME and BSE active equity listings.

    Writes a normalized exchange universe; TejHQ supplies the OHLCV history. A failed exchange
    source is never silently treated as complete; the last-known-good file is
    preserved if no source succeeds.
    """
    session = requests.Session()
    session.headers.update(HEADERS)
    frames: list[pd.DataFrame] = []
    sources: dict[str, dict] = {}
    errors: list[str] = []

    # Explicit URL overrides remain available for controlled deployments/tests.
    print("Universe refresh: starting NSE/BSE security-master downloads", flush=True)
    nse_override = os.getenv("NSE_EQUITY_CSV_URL", "").strip()
    if nse_override:
        try:
            nse, source = _fetch_nse(session, (nse_override,), "Main Board")
            frames.append(nse)
            sources["NSE"] = {"url": source, "rows": len(nse)}
        except Exception as exc:
            errors.append(f"NSE universe: {type(exc).__name__}: {exc}")
    else:
        for label, urls, segment in (
            ("NSE", NSE_MAIN_URLS, "Main Board"),
            ("NSE_SME", NSE_SME_URLS, "SME"),
        ):
            try:
                print(f"Universe refresh: downloading {label}", flush=True)
                data, source = _fetch_nse(session, urls, segment)
                frames.append(data)
                sources[label] = {"url": source, "rows": len(data)}
                print(f"Universe refresh: {label} loaded {len(data)} rows", flush=True)
            except Exception as exc:
                errors.append(f"{label} universe: {type(exc).__name__}: {exc}")

    try:
        print("Universe refresh: downloading BSE", flush=True)
        bse_override = os.getenv("BSE_EQUITY_CSV_URL", "").strip()
        if bse_override:
            frame = _read_csv_url(bse_override, session)
            code_col = _first_column(frame, (os.getenv("BSE_CODE_COLUMN", "Scrip Code"), "SCRIP_CD", "SCRIP_CODE"))
            name_col = _first_column(frame, (os.getenv("BSE_NAME_COLUMN", "Scrip Name"), "Issuer_Name", "Scrip_Name"))
            status_col = _first_column(frame, (os.getenv("BSE_STATUS_COLUMN", "Security Type Flag"), "STATUS"), required=False)
            if status_col:
                frame = frame[frame[status_col].map(_clean).str.upper().isin({"EQ", "ACTIVE", "A", ""})]
            rows = []
            for _, row in frame.iterrows():
                code = re.sub(r"\.0$", "", _clean(row[code_col]))
                code = "".join(ch for ch in code if ch.isdigit())
                name = _clean(row[name_col])
                if code and name:
                    rows.append({"symbol": code, "exchange": "BSE", "yahoo_ticker": f"{code}.BO", "company_name": name, "series": "", "isin": "", "segment": "Equity", "source": bse_override})
            bse = pd.DataFrame(rows)
            if bse.empty:
                raise ValueError("Configured BSE CSV contained no usable active equity rows")
            source = bse_override
        else:
            bse, source = _fetch_bse(session)
        frames.append(bse)
        sources["BSE"] = {"url": source, "rows": len(bse)}
        print(f"Universe refresh: BSE loaded {len(bse)} rows", flush=True)
    except Exception as exc:
        errors.append(f"BSE universe: {type(exc).__name__}: {exc}")

    if not frames:
        raise RuntimeError("No exchange universe could be loaded: " + "; ".join(errors))

    result = pd.concat(frames, ignore_index=True, sort=False).fillna("")
    result = result.drop_duplicates(subset=["symbol", "exchange"], keep="first")
    result = result.sort_values(["exchange", "symbol"]).reset_index(drop=True)
    from pathlib import Path
    path = Path(output)
    path.parent.mkdir(parents=True, exist_ok=True)
    result.to_csv(path, index=False)
    print(f"Universe refresh complete: total={len(result)}", flush=True)
    nse_count = int((result.exchange == "NSE").sum())
    bse_count = int((result.exchange == "BSE").sum())
    return {
        "path": str(path), "total": len(result), "nse": nse_count, "bse": bse_count,
        "sources": sources, "errors": errors, "complete": not errors and nse_count > 0 and bse_count > 0,
    }
