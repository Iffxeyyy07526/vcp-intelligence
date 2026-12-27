from __future__ import annotations
import json, os, re
import requests
from datetime import datetime, timezone
from urllib.parse import quote


def _clean(value: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", value or "")).strip()

def fetch_company_news(company_name: str, symbol: str, limit: int = 12) -> list[dict]:
    """Collect discoverable RSS items. Every item retains its source URL and date."""
    queries = [
        f'"{company_name}" stock India news',
        f'"{symbol}" NSE BSE corporate announcement',
        f'"{company_name}" results management regulatory',
    ]
    urls = [f"https://news.google.com/rss/search?q={quote(q)}&hl=en-IN&gl=IN&ceid=IN:en" for q in queries]
    urls += [x.strip() for x in os.getenv("NEWS_RSS_URLS", "").split(",") if x.strip()]
    import feedparser
    items = {}
    for url in urls:
        try:
            response=requests.get(url,headers={"User-Agent":"VCP-Intelligence/1.0"},timeout=8)
            response.raise_for_status()
            feed = feedparser.parse(response.content)
            for entry in feed.entries:
                title, link = _clean(entry.get("title", "")), entry.get("link", "")
                if not title or not link:
                    continue
                published = entry.get("published", "") or entry.get("updated", "")
                try:
                    parsed = entry.get("published_parsed") or entry.get("updated_parsed")
                    if parsed:
                        from time import mktime
                        published = datetime.fromtimestamp(mktime(parsed), timezone.utc).isoformat()
                except Exception:
                    pass
                items[link] = {"title":title,"summary":_clean(entry.get("summary", ""))[:1800],
                    "url":link,"published_at":published or None,"source_feed":url}
        except Exception:
            continue
    return sorted(items.values(), key=lambda x: x.get("published_at") or "", reverse=True)[:limit]

def research_company(company: str, symbol: str, exchange: str, news: list[dict]) -> dict:
    empty = {"company_name":company,"symbol":symbol,"exchange":exchange,"news":news,
      "positive_developments":[],"negative_developments":[],"neutral_developments":[],
      "potential_catalysts":[],"risk_factors":["Public RSS coverage may be incomplete."],
      "research_summary":"Research unavailable or no source-backed items found.","classification":"INSUFFICIENT_DATA","evidence":[],
      "coverage_note":"Public RSS search only; this is not a complete exchange filing feed."}
    if not news:
        return empty
    key = os.getenv("GEMINI_API_KEY")
    if not key:
        empty["research_summary"] = "Gemini unavailable; source headlines are provided without AI interpretation."
        empty["classification"] = "HEADLINES_ONLY"
        return empty
    try:
        from google import genai
        from google.genai import types
        client = genai.Client(api_key=key)
        schema = {"type":"OBJECT","properties":{
          "positive_developments":{"type":"ARRAY","items":{"type":"STRING"}},
          "negative_developments":{"type":"ARRAY","items":{"type":"STRING"}},
          "neutral_developments":{"type":"ARRAY","items":{"type":"STRING"}},
          "potential_catalysts":{"type":"ARRAY","items":{"type":"STRING"}},
          "risk_factors":{"type":"ARRAY","items":{"type":"STRING"}},
          "research_summary":{"type":"STRING"},
          "classification":{"type":"STRING","enum":["POSITIVE","MIXED","NEGATIVE","NEUTRAL","INSUFFICIENT_DATA"]},
          "evidence":{"type":"ARRAY","items":{"type":"OBJECT","properties":{"claim":{"type":"STRING"},"url":{"type":"STRING"},"publication_date":{"type":"STRING"},"sentiment":{"type":"STRING","enum":["POSITIVE","NEGATIVE","NEUTRAL"]}},"required":["claim","url","publication_date","sentiment"]}}},
          "required":["positive_developments","negative_developments","neutral_developments","potential_catalysts","risk_factors","research_summary","classification","evidence"]}
        prompt = ("Analyze only the supplied source items. Do not infer facts not present. Every factual statement "
          "must reference one or more source URLs and publication dates inline. Separate fact from interpretation. "
          "If dates are absent, say so. Do not claim you checked NSE/BSE filings unless they are in the input.\n" +
          json.dumps({"company":company,"symbol":symbol,"exchange":exchange,"items":news}, ensure_ascii=False))
        response = client.models.generate_content(model=os.getenv("GEMINI_MODEL","gemini-2.5-flash"),contents=prompt,
          config=types.GenerateContentConfig(response_mime_type="application/json",response_schema=schema,temperature=0.1))
        parsed = json.loads(response.text)
        known={item["url"]:item for item in news}
        verified=[]
        for item in parsed.get("evidence",[]):
            source=known.get(item.get("url"))
            if source:
                verified.append({**item,"publication_date":source.get("published_at") or "Publication date unavailable"})
        parsed["evidence"]=verified
        # Retain model-generated factual bullets only when they quote a retrieved source URL.
        for field in ["positive_developments","negative_developments","neutral_developments","potential_catalysts","risk_factors"]:
            parsed[field]=[claim for claim in parsed.get(field,[]) if any(url in claim for url in known)]
        if not any(url in parsed.get("research_summary","") for url in known):
            parsed["research_summary"]="AI summary withheld: it did not cite a retrieved source URL. Review the source headlines and evidence list directly."
        parsed["coverage_note"]="Public RSS search only; NSE/BSE filing coverage is not guaranteed. Verify official exchange disclosures."
        return {**empty, **parsed}
    except Exception as exc:
        # Keep the exact provider diagnostic in the run manifest/PDF (never the API key).
        # This distinguishes quota, model, schema, authentication and transport failures.
        detail = re.sub(r"(?i)(key|token|authorization)(\\s*[:=]\\s*)[^,\\s]+", r"\\1\\2[redacted]", str(exc))
        detail = re.sub(r"\\s+", " ", detail).strip()[:400]
        print(json.dumps({
            "stage": "gemini_research_failed",
            "symbol": symbol,
            "exchange": exchange,
            "error_type": type(exc).__name__,
            "error": detail,
        }), flush=True)
        return {
            **empty,
            "research_summary": f"AI research unavailable ({type(exc).__name__}): {detail or 'No provider detail returned'}. Source headlines are retained without AI interpretation.",
            "classification": "HEADLINES_ONLY",
            "research_error": {"type": type(exc).__name__, "message": detail},
        }
