from __future__ import annotations
import os, time, requests

def send_telegram_document(pdf_path: str, caption: str, retries: int = 3):
    token, chat_id = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat_id: return {"sent":False,"reason":"Telegram credentials not configured"}
    url=f"https://api.telegram.org/bot{token}/sendDocument"
    last=None
    for attempt in range(retries):
        try:
            with open(pdf_path,"rb") as file:
                response=requests.post(url,data={"chat_id":chat_id,"caption":caption[:1024]},files={"document":file},timeout=90)
            response.raise_for_status(); body=response.json()
            if not body.get("ok"): raise RuntimeError(body)
            return {"sent":True,"message_id":body.get("result",{}).get("message_id")}
        except Exception as exc:
            last=f"{type(exc).__name__}: {exc}"
            if attempt+1<retries: time.sleep(2**attempt)
    return {"sent":False,"reason":last}

def send_telegram_message(text: str, retries: int = 3):
    token, chat_id = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat_id: return {"sent":False,"reason":"Telegram credentials not configured"}
    url=f"https://api.telegram.org/bot{token}/sendMessage"; last=None
    for attempt in range(retries):
        try:
            response=requests.post(url,data={"chat_id":chat_id,"text":text[:4096]},timeout=30)
            response.raise_for_status(); body=response.json()
            if not body.get("ok"): raise RuntimeError(body)
            return {"sent":True,"message_id":body.get("result",{}).get("message_id")}
        except Exception as exc:
            last=f"{type(exc).__name__}: {exc}"
            if attempt+1<retries: time.sleep(2**attempt)
    return {"sent":False,"reason":last}
