from scanner.persistence import _dedupe_news_rows
from pathlib import Path
from scanner.delivery import send_telegram_message, send_telegram_document
from scanner.report import create_pdf

def test_telegram_fails_closed_without_credentials(monkeypatch):
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN",raising=False); monkeypatch.delenv("TELEGRAM_CHAT_ID",raising=False)
    assert send_telegram_message("hello")["sent"] is False
    assert send_telegram_document("missing.pdf","hello")["sent"] is False

def test_pdf_generates_with_zero_matches(tmp_path):
    path=tmp_path/"zero.pdf"
    create_pdf(str(path),"2026-12-27",0,[],["No universe rows"],status="INCOMPLETE")
    assert path.exists() and path.stat().st_size>1000

def test_pdf_generates_with_source_backed_research(tmp_path):
    path=tmp_path/"match.pdf"
    row={"symbol":"TEST","exchange":"NSE","company_name":"Test Limited","close":123.4,"passed":10,"as_of":"2026-12-26",
      "conditions":{f"{i}_condition":True for i in range(1,11)},"metrics":{"daily_sma50":100.0},
      "research":{"research_summary":"One reported development.","classification":"NEUTRAL","news":[{"title":"Test headline","url":"https://example.com/news","published_at":"2026-12-26"}]}}
    create_pdf(str(path),"2026-12-27",1,[row],[],nse=1,bse=0,status="COMPLETED")
    assert path.exists() and path.stat().st_size>1000

def test_news_rows_deduplicate_urls_and_keep_richer_summary():
    rows = [
        {"url": "https://example.com/a", "symbol": "AAA", "summary": "short"},
        {"url": "https://example.com/a", "symbol": "BBB", "summary": "a much longer summary"},
        {"url": " ", "symbol": "CCC", "summary": "invalid"},
        {"url": "https://example.com/b", "symbol": "DDD", "summary": ""},
    ]
    result = _dedupe_news_rows(rows)
    assert [row["url"] for row in result] == [
        "https://example.com/a", "https://example.com/b"
    ]
    assert result[0]["summary"] == "a much longer summary"
    assert result[0]["symbol"] == "BBB"
