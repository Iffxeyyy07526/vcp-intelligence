# Claude implementation prompt

You are the lead quant engineer and full-stack engineer for VCP Intelligence.

Build on this starter repository. Preserve the ten-condition formula exactly as transcribed in README.md and scanner/vcp.py. Do not silently reinterpret conditions. First create a formula-validation document that lists every ambiguity and asks for a known-symbol/date comparison against the source scanner.

## Product
A daily NSE/BSE equity research tool:
- 09:30 Asia/Kolkata weekday scan
- yfinance historical daily OHLCV for personal-research MVP
- deterministic Python VCP scanner
- news collection from configured RSS feeds and official corporate announcement links
- Gemini-assisted summarization of supplied source material only
- Supabase persistence
- Telegram PDF delivery
- Next.js dashboard hosted on Vercel

## Non-negotiable engineering rules
1. Never use an LLM to calculate technical indicators or decide formula pass/fail.
2. Use completed daily candles and completed weekly candles only.
3. Store the data timestamp, provider, ticker, and data-quality status.
4. Fail closed on missing or stale OHLCV, NaN indicators, bad symbol mappings, or insufficient history.
5. Do not fabricate news. Every claim must retain a source URL and publication date.
6. Do not claim yfinance is an official exchange feed, guaranteed complete, real-time, or licensed for redistribution.
7. Do not commit secrets. Use GitHub Actions secrets and Vercel environment variables.
8. Add idempotency so a scan date is delivered once unless manually overridden.
9. Add retry/backoff, request throttling, structured logs, and per-symbol failure reporting.
10. Build an admin-only dashboard; never expose Supabase service-role credentials in browser code.
11. Add tests for all ten conditions, weekly resampling, holidays, missing bars, split adjustments, and boundary values.
12. Add a data-source and terms-of-use review before any public or commercial distribution.

## Deliverables
- Robust ticker-universe importer with NSE/BSE symbol validation and deduplication.
- Market-data provider interface with yfinance implementation and replaceable adapters.
- Formula engine with transparent condition-level results.
- Data-quality dashboard and scan history.
- News-source registry and company-news matching.
- Gemini research agent with JSON schema output and source citations.
- PDF report with charts, stock pages, source links, and no-match report.
- Telegram delivery with message + document, retry and duplicate prevention.
- Supabase schema, RLS policies, migrations and seed data.
- Vercel Next.js dashboard with overview, scanner, stock detail, news, reports and settings.
- GitHub Actions schedule plus manual dispatch.
- Deployment instructions and `.env.example`.
- Unit/integration tests and sample fixture data.

## Acceptance criteria
- A test fixture can deterministically prove each of the ten conditions independently.
- Every scanned symbol has a result or explicit failure reason.
- A report is generated even when zero stocks pass.
- Telegram delivery is recorded and duplicate delivery is prevented.
- Dashboard shows the last successful scan and data freshness.
- All displayed research claims link to source material.
- No unsupported claim of complete NSE/BSE coverage is made.

Work in small, reviewable commits. Before implementing a complex feature, inspect the existing code and report assumptions. Do not invent provider endpoints or API schemas.
