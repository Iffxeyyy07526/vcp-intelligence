from __future__ import annotations
import argparse, hashlib, json, os, sys
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
import pandas as pd
from dotenv import load_dotenv
from scanner.market_data import completed_daily_bars
from scanner.tej_bazaar import TejBazaarProvider
from scanner.vcp import evaluate_vcp, CONDITION_NAMES
from scanner.report import create_pdf
from scanner.delivery import send_telegram_document, send_telegram_message
from scanner.persistence import save_scan, upload_report, delivery_previously_sent, log_delivery, save_market_history_batch, log_agent_event, update_scan_status
from scanner.news import fetch_company_news, research_company
from scanner.universe import refresh_universe

IST=ZoneInfo("Asia/Kolkata")
def _failure(row, reason):
    return {"symbol":str(row.get("symbol","")),"exchange":str(row.get("exchange","")),"yahoo_ticker":str(row.get("yahoo_ticker","")),"company_name":str(row.get("company_name","")),"provider":str(row.get("provider","tej-bazaar")),"eligible":False,"passed":0,"total":10,"error":reason,"conditions":{k:False for k in CONDITION_NAMES},"metrics":{}}
def _exchange_holidays(exchange: str, holiday_file: str) -> set[str]:
    p=Path(holiday_file)
    if not p.exists(): return set()
    try:
        h=pd.read_csv(p,dtype=str).fillna("")
        if "date" not in h: return set()
        if "exchange" in h: h=h[h["exchange"].isin([exchange,"ALL","*"]) | (h["exchange"]=="")]
        return set(h["date"].astype(str))
    except Exception: return set()

def _expected_previous_session(scan_date: str, exchange: str, holiday_file: str) -> str:
    day=datetime.fromisoformat(scan_date).date()-timedelta(days=1)
    holidays=_exchange_holidays(exchange,holiday_file)
    while day.weekday()>=5 or day.isoformat() in holidays: day-=timedelta(days=1)
    return day.isoformat()

def _market_closed(date_value: str, path: str) -> bool:
    day=datetime.fromisoformat(date_value).date()
    if day.weekday()>=5: return True
    all_holidays=_exchange_holidays("ALL",path)
    if date_value in all_holidays: return True
    nse=_exchange_holidays("NSE",path); bse=_exchange_holidays("BSE",path)
    return date_value in nse and date_value in bse

def main():
    load_dotenv()
    ap=argparse.ArgumentParser()
    ap.add_argument("--universe",default="data/universe.csv"); ap.add_argument("--out",default="output")
    ap.add_argument("--force",action="store_true",help="Run even on configured market holidays"); ap.add_argument("--refresh-universe",action="store_true")
    ap.add_argument("--as-of",help="Override scan date in YYYY-MM-DD for deterministic tests")
    args=ap.parse_args(); now=datetime.now(IST); scan_date=args.as_of or now.date().isoformat()
    out=Path(args.out); out.mkdir(parents=True,exist_ok=True)
    universe_info=None; bootstrap_errors=[]
    provider=TejBazaarProvider()
    if args.refresh_universe:
        try:
            universe_info=provider.refresh_universe(args.universe, as_of=datetime.fromisoformat(scan_date).date())
            print(json.dumps({"universe_refresh":universe_info},indent=2))
        except Exception as exc:
            bootstrap_errors.append(f"Universe refresh failed: {type(exc).__name__}: {exc}")
    if not args.force and _market_closed(scan_date,os.getenv("MARKET_HOLIDAYS_FILE","data/market_holidays.csv")):
        print(json.dumps({"status":"SKIPPED_HOLIDAY","date":scan_date})); return
    started=datetime.now(IST).isoformat()
    if Path(args.universe).exists(): universe=pd.read_csv(args.universe,dtype=str).fillna("")
    else: universe=pd.DataFrame(columns=["symbol","exchange","yahoo_ticker","company_name"])
    required={"symbol","exchange","yahoo_ticker","company_name"}
    if not required.issubset(universe.columns): raise ValueError(f"Universe missing columns: {sorted(required-set(universe.columns))}")
    universe=universe.drop_duplicates(subset=["symbol","exchange"],keep="first")
    digest=hashlib.sha256("|".join(universe["yahoo_ticker"].tolist()).encode()).hexdigest()[:10]
    run_id=f"{scan_date}-{digest}"
    if universe_info is not None:
        try:
            log_agent_event(run_id,"universe_builder","INFO" if universe_info.get("complete") else "WARNING","exchange_universe_refreshed",universe_info)
        except Exception as exc:
            print(f"Universe Builder agent log unavailable: {type(exc).__name__}: {exc}")
    results=[]; errors=list(bootstrap_errors); matches=[]
    holiday_file=os.getenv("MARKET_HOLIDAYS_FILE","data/market_holidays.csv")
    if "market_data_key" in universe.columns:
        to_download=universe["market_data_key"].astype(str).str.strip().tolist()
    else:
        to_download=[f"{str(r.exchange).upper()}:{str(r.symbol).upper()}" for r in universe.itertuples()]
    download_start=(datetime.fromisoformat(scan_date).date()-timedelta(days=900)).isoformat()
    print(json.dumps({"stage":"market_data_download_started","symbols":len(to_download),"start":download_start,"provider":"tejhq-hybrid-eod"}),flush=True)
    bulk_data=provider.download_many(to_download,start=download_start,batch_size=50)
    exchange_downloads = {}
    for exchange in ("NSE", "BSE"):
        exchange_rows = universe[universe["exchange"].astype(str).str.upper() == exchange]
        if "market_data_key" in exchange_rows.columns:
            requested = exchange_rows["market_data_key"].astype(str).str.strip().tolist()
        else:
            requested = [f"{exchange}:{str(r.symbol).upper()}" for r in exchange_rows.itertuples()]
        received = sum(1 for ticker in requested if ticker in bulk_data)
        exchange_downloads[exchange] = {
            "requested": len(requested),
            "received": received,
            "missing": len(requested) - received,
            "success_rate_pct": round((received / len(requested) * 100), 2) if requested else 0.0,
        }
    print(json.dumps({
        "stage":"market_data_download_finished",
        "requested":len(to_download),
        "received":len(bulk_data),
        "missing":len(to_download)-len(bulk_data),
        "exchange_coverage":exchange_downloads,
    }),flush=True)
    history_to_save=[]
    for _,raw in universe.iterrows():
        row=raw.to_dict(); ticker=row["yahoo_ticker"].strip()
        market_key = str(row.get("market_data_key") or (str(row.get("exchange", "")).upper() + ":" + str(row.get("symbol", "")).upper())).strip()
        try:
            downloaded=bulk_data.get(market_key)
            if downloaded is None: raise RuntimeError(f"TejHQ returned no valid OHLCV for {market_key}")
            merged=downloaded.frame
            downloaded_at=downloaded.downloaded_at
            bars=completed_daily_bars(merged,as_of=datetime.fromisoformat(scan_date).date())
            if bars.empty: raise ValueError("No completed daily candles before scan date")
            expected=_expected_previous_session(scan_date,row["exchange"],holiday_file)
            if bars.index[-1].date().isoformat()!=expected:
                raise ValueError(f"Market data freshness failure: expected last session {expected}, received {bars.index[-1].date()}")
            exchange_holidays=_exchange_holidays(row["exchange"],holiday_file)
            result=evaluate_vcp(bars,holiday_dates=exchange_holidays)
            if int(result.get("passed",0)) >= 7:
                history_to_save.append({"symbol":row["symbol"],"exchange":row["exchange"],"company_name":row["company_name"],"yahoo_ticker":ticker,"provider":downloaded.provider,"frame":merged,"holiday_dates":exchange_holidays})
            if result.get("error"): errors.append(f"{ticker}: {result['error']}")
            record={"symbol":row["symbol"],"exchange":row["exchange"],"yahoo_ticker":ticker,"company_name":row["company_name"],**result,"provider":downloaded.provider,"downloaded_at":downloaded_at}
            results.append(record)
            if record.get("eligible"):
                news=fetch_company_news(record["company_name"],record["symbol"])
                record["research"]=research_company(record["company_name"],record["symbol"],record["exchange"],news)
                if record["research"].get("research_error"):
                    detail = record["research"]["research_error"]
                    errors.append(f"{ticker}: Gemini research failed: {detail.get('type', 'UnknownError')} - {detail.get('message', '')}")
                elif news and record["research"].get("classification") == "HEADLINES_ONLY":
                    errors.append(f"{ticker}: AI research unavailable; headlines-only fallback used.")
                matches.append(record)
        except Exception as exc:
            record=_failure(row,f"{type(exc).__name__}: {exc}"); results.append(record)
            errors.append(f"{ticker or row['symbol']}: {record['error']}")
        if len(results) % 100 == 0 or len(results) == len(universe):
            print(json.dumps({"stage":"screening_progress","processed":len(results),"total":len(universe),"vcp_matches":len(matches)}),flush=True)
    print(json.dumps({"stage":"symbol_screening_finished","processed":len(results),"history_ready":len(history_to_save),"matches":len(matches)}),flush=True)
    history_persistence={"saved":False}
    if history_to_save:
        try:
            history_persistence=save_market_history_batch(history_to_save)
            if not history_persistence.get("saved"):
                errors.append(f"Supabase history persistence unavailable: {history_persistence.get('reason','unknown error')}")
            else:
                print(json.dumps({"stage":"market_history_persisted",**history_persistence}),flush=True)
        except Exception as exc:
            errors.append(f"Supabase history persistence failed: {type(exc).__name__}: {exc}")
    completed=datetime.now(IST).isoformat(); nse=sum(r["exchange"].upper()=="NSE" for r in results); bse=sum(r["exchange"].upper()=="BSE" for r in results)
    min_universe=int(os.getenv("MIN_UNIVERSE_SIZE","100"))
    universe_errors=(universe_info or {}).get("errors",[])
    if len(universe)<min_universe: errors.append(f"Universe coverage warning: {len(universe)} symbols is below configured minimum {min_universe}.")
    min_nse=int(os.getenv("MIN_NSE_SYMBOLS","1000")); min_bse=int(os.getenv("MIN_BSE_SYMBOLS","1000"))
    if nse<min_nse: errors.append(f"NSE universe warning: {nse} symbols is below configured minimum {min_nse}.")
    if bse<min_bse: errors.append(f"BSE universe warning: {bse} symbols is below configured minimum {min_bse}.")
    min_nse_data=float(os.getenv("MIN_NSE_DATA_COVERAGE_PCT","90"))
    min_bse_data=float(os.getenv("MIN_BSE_DATA_COVERAGE_PCT","90"))
    nse_data_pct = exchange_downloads["NSE"]["success_rate_pct"]
    bse_data_pct = exchange_downloads["BSE"]["success_rate_pct"]
    if nse_data_pct < min_nse_data:
        errors.append(f"NSE market-data coverage {nse_data_pct}% is below required {min_nse_data}%.")
    if bse_data_pct < min_bse_data:
        errors.append(f"BSE market-data coverage {bse_data_pct}% is below required {min_bse_data}%.")
    errors.extend(universe_errors)
    status="COMPLETED" if len(results)==len(universe) and not errors else "INCOMPLETE"
    pdf=out/f"VCP_INTELLIGENCE_{scan_date.replace('-','_')}.pdf"
    near_matches=sum(7 <= int(r.get("passed",0)) < 10 for r in results)
    create_pdf(str(pdf),scan_date,len(results),matches,errors,nse=nse,bse=bse,near_matches=near_matches,started=started,completed=completed,status=status,all_results=results,provider="TejHQ hybrid EOD")
    pd.DataFrame(results).to_csv(out/f"vcp_results_{scan_date}.csv",index=False)
    (out/f"vcp_results_{scan_date}.json").write_text(json.dumps(results,indent=2,default=str),encoding="utf-8")
    summary={"total":len(results),"nse":nse,"bse":bse,"matches":len(matches),"near_matches":sum(7 <= int(r.get("passed",0)) < 10 for r in results),"failures":len(errors),"status":status,"market_data_exchange_coverage":exchange_downloads}
    persistence={"saved":False}
    try:
        persistence=save_scan(results,scan_date,run_id,status,summary,started_at=started)
        if not persistence.get("saved"):
            errors.append(f"Supabase persistence unavailable: {persistence.get('reason','unknown error')}")
            status="INCOMPLETE"
        log_agent_event(run_id,"market_scanner","INFO","scan_completed",summary)
        for candidate in matches:
            log_agent_event(run_id,"equity_research","INFO","research_completed",{"symbol":candidate["symbol"],"items":len(candidate.get("research",{}).get("news",[])),"classification":candidate.get("research",{}).get("classification")})
        if errors: log_agent_event(run_id,"market_scanner","WARNING","scan_data_issues",{"errors":errors[:100]})
        report_upload=upload_report(run_id,scan_date,str(pdf)) if persistence.get("saved") else {"uploaded":False,"reason":"Database unavailable"}
    except Exception as exc:
        errors.append(f"Supabase: {type(exc).__name__}: {exc}"); status="INCOMPLETE"; report_upload={"uploaded":False,"reason":str(exc)}
    if not report_upload.get("uploaded"):
        errors.append(f"Supabase report upload failed: {report_upload.get('reason','unknown error')}")
        status="INCOMPLETE"
    caption=f"VCP Intelligence | {scan_date}\nScanned: {len(results)} | Matches: {len(matches)} | Status: {status}"
    try: document_already_sent=delivery_previously_sent(run_id,"telegram_document")
    except Exception as exc: document_already_sent=False; errors.append(f"Telegram deduplication check failed: {exc}")
    if document_already_sent:
        delivery={"sent":True,"skipped":"Already delivered for this run"}
    else:
        delivery=send_telegram_document(str(pdf),caption)
        try: log_agent_event(run_id,"telegram_delivery","INFO" if delivery.get("sent") else "ERROR","document_delivery",delivery)
        except Exception: pass
        try: log_delivery(run_id,"telegram_document",delivery)
        except Exception as exc: errors.append(f"Delivery log: {exc}")
    try: message_already_sent=delivery_previously_sent(run_id,"telegram_message")
    except Exception as exc: message_already_sent=False; errors.append(f"Telegram message deduplication check failed: {exc}")
    if message_already_sent:
        message={"sent":True,"skipped":"Already delivered for this run"}
    else:
        message=send_telegram_message(caption)
        try: log_delivery(run_id,"telegram_message",message)
        except Exception as exc: errors.append(f"Message log: {exc}")
    if not delivery.get("sent"):
        errors.append(f"Telegram PDF delivery failed: {delivery.get('reason','unknown error')}")
        status="INCOMPLETE"
    if not message.get("sent"):
        errors.append(f"Telegram morning message failed: {message.get('reason','unknown error')}")
        status="INCOMPLETE"
    summary["status"]=status; summary["failures"]=len(errors)
    try: update_scan_status(run_id,status,summary)
    except Exception as exc: errors.append(f"Final status update failed: {exc}")
    manifest={"run_id":run_id,"date":scan_date,"started_at":started,"completed_at":datetime.now(IST).isoformat(),"status":status,"summary":summary,"persistence":persistence,"history_persistence":history_persistence,"report_upload":report_upload,"telegram_message":message,"telegram_document":delivery,"errors":errors}
    (out/f"manifest_{scan_date}.json").write_text(json.dumps(manifest,indent=2,default=str),encoding="utf-8")
    print(json.dumps(manifest,indent=2,default=str))
    if status!="COMPLETED": sys.exit(2)
if __name__=="__main__": main()
