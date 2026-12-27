from __future__ import annotations
import os
import pandas as pd
from datetime import datetime, timezone

def _client():
    url, key = os.getenv("SUPABASE_URL"), os.getenv("SUPABASE_SERVICE_ROLE_KEY")
    if not url or not key: return None
    from supabase import create_client
    return create_client(url, key)

def save_scan(rows: list[dict], scan_date: str, run_id: str, status: str, summary: dict, started_at: str | None = None):
    client = _client()
    if client is None: return {"saved":False,"reason":"Supabase credentials not configured"}
    scan = {"run_id":run_id,"scan_date":scan_date,"status":status,"summary":summary,"started_at":started_at,"completed_at":datetime.now(timezone.utc).isoformat()}
    client.table("vcp_scans").upsert(scan,on_conflict="run_id").execute()
    payload=[]
    for r in rows:
        payload.append({"run_id":run_id,"scan_date":scan_date,"symbol":r["symbol"],"exchange":r["exchange"],
          "yahoo_ticker":r["yahoo_ticker"],"company_name":r.get("company_name"),"passed":r.get("passed",0),
          "total":10,"eligible":bool(r.get("eligible")),"close":r.get("close"),"as_of":r.get("as_of"),
          "error":r.get("error"),"conditions":r.get("conditions",{}),"metrics":r.get("metrics",{}),
          "provider":r.get("provider","yfinance"),"downloaded_at":r.get("downloaded_at")})
    for start in range(0,len(payload),500):
        client.table("vcp_results").upsert(payload[start:start+500],on_conflict="run_id,symbol,exchange").execute()
    result_ids={}; offset=0
    while True:
        page=client.table("vcp_results").select("id,symbol,exchange").eq("run_id",run_id).range(offset,offset+999).execute().data or []
        for item in page: result_ids[(item["symbol"],item["exchange"])]=item["id"]
        if len(page)<1000: break
        offset+=1000
    condition_rows=[]
    for r in rows:
        result_id=result_ids.get((r["symbol"],r["exchange"]))
        if result_id:
            for number,(key,passed) in enumerate(r.get("conditions",{}).items(),1):
                condition_rows.append({"result_id":result_id,"condition_number":number,"condition_key":key,"passed":bool(passed)})
    for start in range(0,len(condition_rows),500):
        client.table("vcp_conditions").upsert(condition_rows[start:start+500],on_conflict="result_id,condition_number").execute()
    research=[]
    for r in rows:
        if r.get("research"):
            research.append({"run_id":run_id,"symbol":r["symbol"],"exchange":r["exchange"],"payload":r["research"]})
    if research: client.table("company_research").upsert(research,on_conflict="run_id,symbol,exchange").execute()
    news_rows=[]
    for r in rows:
        for article in (r.get("research") or {}).get("news",[]):
            if article.get("url"):
                news_rows.append({"symbol":r["symbol"],"exchange":r["exchange"],"title":article.get("title","Untitled"),
                  "url":article["url"],"published_at":article.get("published_at"),"summary":article.get("summary"),"source":article.get("source_feed")})
    if news_rows:
        for start in range(0,len(news_rows),500): client.table("company_news").upsert(news_rows[start:start+500],on_conflict="url").execute()
    return {"saved":True,"count":len(payload)}

def delivery_previously_sent(run_id: str, channel: str) -> bool:
    client=_client()
    if client is None: return False
    result=client.table("delivery_logs").select("status").eq("run_id",run_id).eq("channel",channel).limit(1).execute()
    return bool(result.data and result.data[0].get("status")=="SENT")

def log_delivery(run_id: str, channel: str, result: dict):
    client=_client()
    if client is None: return
    payload={"run_id":run_id,"channel":channel,"status":"SENT" if result.get("sent") else "FAILED",
      "provider_message_id":str(result.get("message_id")) if result.get("message_id") else None,"details":result}
    client.table("delivery_logs").upsert(payload,on_conflict="run_id,channel").execute()

def upload_report(run_id: str, scan_date: str, report_path: str):
    client=_client()
    if client is None: return {"uploaded":False,"reason":"Supabase credentials not configured"}
    from pathlib import Path
    import hashlib
    path=Path(report_path); data=path.read_bytes(); checksum=hashlib.sha256(data).hexdigest()
    bucket=os.getenv("SUPABASE_REPORT_BUCKET","vcp-reports")
    storage_path=f"{scan_date}/{path.name}"
    client.storage.from_(bucket).upload(storage_path,data,file_options={"content-type":"application/pdf","upsert":"true"})
    client.table("daily_reports").upsert({"run_id":run_id,"report_date":scan_date,"storage_path":storage_path,"file_name":path.name,"checksum":checksum},on_conflict="run_id").execute()
    return {"uploaded":True,"storage_path":storage_path,"checksum":checksum}

def load_market_history(symbol: str, exchange: str, start_date: str | None = None) -> pd.DataFrame:
    client=_client()
    if client is None: return __import__('pandas').DataFrame()
    stocks=client.table("stocks").select("id").eq("symbol",symbol).eq("exchange",exchange).limit(1).execute()
    if not stocks.data: return __import__('pandas').DataFrame()
    stock_id=stocks.data[0]["id"]; rows=[]; offset=0
    while True:
        query=client.table("ohlcv_daily").select("candle_date,open,high,low,close,volume").eq("stock_id",stock_id).eq("provider","yfinance").order("candle_date")
        if start_date: query=query.gte("candle_date",start_date)
        page=query.range(offset,offset+999).execute().data or []
        rows.extend(page)
        if len(page)<1000: break
        offset+=1000
    if not rows: return __import__('pandas').DataFrame()
    import pandas as pd
    frame=pd.DataFrame(rows).rename(columns={"open":"Open","high":"High","low":"Low","close":"Close","volume":"Volume"})
    frame.index=pd.to_datetime(frame.pop("candle_date"))
    for c in ["Open","High","Low","Close","Volume"]: frame[c]=pd.to_numeric(frame[c],errors="coerce")
    return frame.dropna(subset=["Close"]).sort_index()

def save_market_history(symbol: str, exchange: str, company_name: str, yahoo_ticker: str, frame, holiday_dates: set[str] | None = None, daily_since: str | None = None):
    client=_client()
    if client is None: return {"saved":False,"reason":"Supabase credentials not configured"}
    stock=client.table("stocks").upsert({"symbol":symbol,"exchange":exchange,"company_name":company_name,"active":True},on_conflict="symbol,exchange").execute().data[0]
    stock_id=stock["id"]
    client.table("stock_symbols").upsert({"stock_id":stock_id,"yahoo_ticker":yahoo_ticker,"mapping_source":"Yahoo Finance convention"},on_conflict="yahoo_ticker").execute()
    payload=[]
    daily_frame=frame.loc[frame.index >= pd.Timestamp(daily_since)] if daily_since else frame
    for idx,row in daily_frame.iterrows():
        payload.append({"stock_id":stock_id,"candle_date":idx.date().isoformat(),"open":float(row.Open),"high":float(row.High),"low":float(row.Low),"close":float(row.Close),"volume":int(row.Volume) if row.Volume==row.Volume else None,"provider":"yfinance"})
    for start in range(0,len(payload),500):
        client.table("ohlcv_daily").upsert(payload[start:start+500],on_conflict="stock_id,candle_date,provider").execute()
    from scanner.vcp import completed_weekly_from_daily
    weekly=completed_weekly_from_daily(frame,holiday_dates)
    if daily_since: weekly=weekly.loc[weekly.index >= pd.Timestamp(daily_since)]
    weekly_payload=[]
    for idx,row in weekly.iterrows():
        weekly_payload.append({"stock_id":stock_id,"week_ending":idx.date().isoformat(),"open":float(row.Open),"high":float(row.High),"low":float(row.Low),"close":float(row.Close),"volume":int(row.Volume) if row.Volume==row.Volume else None,"provider":"yfinance"})
    for start in range(0,len(weekly_payload),500):
        client.table("ohlcv_weekly").upsert(weekly_payload[start:start+500],on_conflict="stock_id,week_ending,provider").execute()
    return {"saved":True,"count":len(payload),"weekly_count":len(weekly_payload)}


def log_agent_event(run_id: str, agent: str, level: str, event: str, details: dict | None = None):
    client=_client()
    if client is None: return
    client.table("agent_logs").insert({"run_id":run_id,"agent":agent,"level":level,"event":event,"details":details or {}}).execute()


def update_scan_status(run_id: str, status: str, summary: dict | None = None):
    client=_client()
    if client is None: return
    payload={"status":status,"completed_at":datetime.now(timezone.utc).isoformat()}
    if summary is not None: payload["summary"]=summary
    client.table("vcp_scans").update(payload).eq("run_id",run_id).execute()

def save_market_history_batch(records: list[dict]):
    """Persist many symbols with bounded bulk upserts instead of 3+ requests per ticker."""
    client = _client()
    if client is None:
        return {"saved": False, "reason": "Supabase credentials not configured"}
    from scanner.vcp import completed_weekly_from_daily

    stock_rows = [{
        "symbol": item["symbol"], "exchange": item["exchange"],
        "company_name": item["company_name"], "active": True,
    } for item in records]
    stock_response = client.table("stocks").upsert(
        stock_rows, on_conflict="symbol,exchange"
    ).select("id,symbol,exchange").execute()
    stock_ids = {
        (row["symbol"], row["exchange"]): row["id"]
        for row in (stock_response.data or [])
    }
    if len(stock_ids) != len(stock_rows):
        raise RuntimeError(
            f"Supabase returned {len(stock_ids)} stock IDs for {len(stock_rows)} stock rows"
        )

    symbol_rows = [{
        "stock_id": stock_ids[(item["symbol"], item["exchange"])],
        "yahoo_ticker": item["yahoo_ticker"],
        "mapping_source": item.get("provider", "TejHQ market data"),
    } for item in records]
    for start in range(0, len(symbol_rows), 500):
        client.table("stock_symbols").upsert(
            symbol_rows[start:start + 500], on_conflict="yahoo_ticker"
        ).execute()

    daily_rows, weekly_rows = [], []
    for item in records:
        stock_id = stock_ids[(item["symbol"], item["exchange"])]
        frame = item["frame"]
        for idx, row in frame.iterrows():
            daily_rows.append({
                "stock_id": stock_id, "candle_date": idx.date().isoformat(),
                "open": float(row.Open), "high": float(row.High),
                "low": float(row.Low), "close": float(row.Close),
                "volume": int(row.Volume) if pd.notna(row.Volume) else None,
                "provider": item.get("provider", "tejhq-hybrid-eod"),
            })
        weekly = completed_weekly_from_daily(frame, item.get("holiday_dates"))
        for idx, row in weekly.iterrows():
            weekly_rows.append({
                "stock_id": stock_id, "week_ending": idx.date().isoformat(),
                "open": float(row.Open), "high": float(row.High),
                "low": float(row.Low), "close": float(row.Close),
                "volume": int(row.Volume) if pd.notna(row.Volume) else None,
                "provider": "yfinance",
            })

    for start in range(0, len(daily_rows), 500):
        client.table("ohlcv_daily").upsert(
            daily_rows[start:start + 500],
            on_conflict="stock_id,candle_date,provider"
        ).execute()
    for start in range(0, len(weekly_rows), 500):
        client.table("ohlcv_weekly").upsert(
            weekly_rows[start:start + 500],
            on_conflict="stock_id,week_ending,provider"
        ).execute()
    return {
        "saved": True, "stocks": len(stock_rows),
        "daily_rows": len(daily_rows), "weekly_rows": len(weekly_rows),
    }
