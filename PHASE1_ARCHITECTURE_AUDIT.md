# VCP Intelligence — Phase 1 Architecture Audit

**Audit date:** 2026-12-27  
**Scope:** `vcp-intelligence-starter.zip` supplied by the project owner  
**Phase:** 1 — repository inspection and architecture documentation  
**Status:** Audit complete; implementation phases not yet started.

## 1. Repository inventory

| Area | Existing files | Current role |
|---|---|---|
| Market scanner | `scanner/vcp.py`, `scanner/market_data.py`, `scanner/run.py` | yfinance daily OHLCV download, weekly resampling, deterministic formula evaluation, sequential orchestration |
| Research | `scanner/news.py` | Configured RSS ingestion and optional Gemini summary |
| Persistence | `scanner/persistence.py`, `supabase/schema.sql` | Minimal `vcp_results` upsert and one-table schema |
| Reporting | `scanner/report.py` | Basic ReportLab PDF with match list and RSS source links |
| Delivery | `scanner/delivery.py` | Telegram `sendDocument` call |
| Frontend | `web/app/page.tsx`, `web/app/layout.tsx`, `web/package.json` | Minimal server-rendered Next.js results table |
| Automation | `.github/workflows/daily-vcp.yml` | GitHub Actions weekday schedule and manual dispatch |
| Tests | `tests/test_vcp.py` | One insufficient-history test |
| Universe | `data/universe.csv` | Five NSE example tickers only |
| Configuration | `.env.example`, `requirements.txt`, `.gitignore` | Environment-variable placeholders and Python dependencies |

## 2. Existing end-to-end flow

1. GitHub Actions starts `python -m scanner.run` at the configured cron time or by manual dispatch.
2. `scanner.run` reads the CSV universe.
3. For each row, `market_data.download_daily` downloads up to five years of daily Yahoo Finance OHLCV.
4. `vcp.evaluate_vcp` resamples daily data to Friday-ending weekly bars and evaluates ten Boolean conditions.
5. Eligible rows are sent to configured RSS matching and optional Gemini summarisation.
6. Results are written to CSV/JSON and a basic PDF is generated.
7. `persistence.save_results` optionally upserts rows into Supabase.
8. `delivery.send_telegram_document` optionally sends the PDF.
9. The Next.js home page reads `vcp_results` server-side and renders a basic table.

## 3. Phase 1 findings

### Strengths already present
- Technical screening is deterministic Python rather than LLM-driven.
- The ten conditions are individually named in the result payload.
- The code attempts to exclude the incomplete current weekly bucket.
- Insufficient-history and missing-OHLCV cases fail closed.
- The workflow has a manual GitHub Actions trigger.
- Supabase service-role credentials are referenced server-side, not in client components.
- The PDF path supports a zero-match report.
- The README correctly warns that Yahoo/yfinance coverage and timing are not guaranteed.

### Gaps against the requested product
1. **Universe coverage:** the CSV has five examples, not a complete maintained NSE/BSE universe. No importer, symbol validation or deduplication exists.
2. **Market data:** no persistent OHLCV cache, corporate-action reconciliation, provider metadata, robust throttling, freshness gate or explicit per-symbol failure record exists. Retry backoff exists, but there is no general request pacing.
3. **Formula validation:** only one test exists. Conditions 4, 5 and 6 are explicitly interpreted in code but have not been compared against a known result from the source scanner.
4. **Scan completeness:** failed tickers are added to a text error list, but do not receive a persisted per-symbol result row. The scan does not expose a formal complete/incomplete state.
5. **Weekly candle semantics:** Friday-ending resampling and exchange holiday/week-boundary behavior need fixture-based verification. The current implementation should be tested with a holiday Friday and a mid-week latest daily bar.
6. **News research:** only user-configured RSS feeds are searched. There is no implemented NSE/BSE announcement adapter, source registry, structured source-backed JSON schema, promoter/bulk-deal/event coverage, or explicit publication-date validation.
7. **Gemini:** output is free-form text, not schema-validated structured JSON. The model is instructed to use supplied items, but the system does not validate each generated claim against its source.
8. **Persistence:** only `vcp_results` is defined. The requested scan, conditions, OHLCV, news, research, reports, logs and settings tables are absent.
9. **Idempotency:** result upserts are idempotent at the row key, but scan-run creation and Telegram delivery are not deduplicated. Telegram is called on each run.
10. **Reporting:** PDF is a basic summary/table. It lacks the full ten-condition checklist per company, detailed technical metrics, charts, source-backed structured intelligence, execution timing, exchange counts and data-quality status.
11. **Telegram:** only a document is sent; no separate morning message, delivery log, retry policy or duplicate prevention exists.
12. **Dashboard:** only one overview page exists. There is no authentication/role enforcement, filtering, detail views, news, reports, monitoring or data-quality page.
13. **Scheduling:** cron `0 4 * * 1-5` corresponds to 09:30 IST, but runs every weekday without an Indian exchange holiday calendar. GitHub Actions is not a precise-time scheduler.
14. **Testing:** no condition-by-condition fixtures, resampling tests, market-data tests, news/PDF/Telegram/Supabase tests, scheduler tests or integration tests exist.
15. **Deployment:** no verified deployment or environment setup exists. The project has not been deployed as part of this audit.

## 4. Formula risks requiring owner validation

The current implementation has deliberately chosen interpretations for ambiguous source-DSL expressions:

- **Condition 4:** implemented as `min(last 50 weekly bars of (weekly Low × 1.3))`, then `Daily Close >= that level`.
- **Condition 5:** implemented as `max(last 50 weekly bars of (weekly High × 0.75))`, then `Daily Close >= that level`.
- **Condition 6:** implemented as `Daily EMA(13)[20 trading sessions ago] > Weekly EMA(26)[20 completed weekly bars ago]`.
- **Condition 9:** implemented using a linearly weighted moving average with weights 1 through 8, with the latest observation receiving weight 8.

These are not claimed to be equivalent to the original scanner until checked against at least one known symbol and date with the original scanner output. Condition 4/5 could mean a rolling min/max of a transformed series or a different DSL evaluation order; condition 6 mixes daily and weekly lookbacks. No silent reinterpretation should be made.

## 5. Proposed target architecture

```text
GitHub Actions (09:30 Asia/Kolkata, weekdays + manual)
                  |
                  v
        Scan Orchestrator / Run ID
                  |
       +----------+-----------+
       |                      |
       v                      v
 Universe Registry      Market Data Adapter
       |                 (yfinance first)
       |                      |
       |                OHLCV Cache / QA
       |                      |
       +----------+-----------+
                  |
                  v
        Deterministic VCP Engine
         (10 condition results)
                  |
          +-------+--------+
          |                |
          v                v
    Supabase Results   Failure / QA Ledger
          |
          v (only 10/10)
    Research Queue
          |
          v
    News Source Adapters
    - configured RSS
    - official NSE/BSE sources, subject to access validation
    - company IR pages where discoverable
          |
          v
    Gemini Research Structurer
    (source-constrained JSON + validation)
          |
          v
    Report Generator (ReportLab)
          |
          +-------------------+
          |                   |
          v                   v
     Supabase Storage    Telegram Delivery
          |                   |
          +---------+---------+
                    |
                    v
          Next.js Dashboard (Vercel)
          authenticated server-side data access
```

## 6. Recommended implementation order

1. **Phase 2 — Universe and market data:** formal provider interface, universe schema/importer, symbol checks, throttling, retry, cache, completed-candle and freshness validation, explicit per-symbol outcomes.
2. **Phase 3 — Formula engine:** preserve the exact ten expressions, isolate indicator helpers, document unresolved DSL interpretations, create independent boundary/fixture tests, and compare with original scanner output when supplied.
3. **Phase 4 — Supabase:** migrations for all requested entities, scan-run lifecycle, condition rows, idempotency keys, RLS and server-only service-role access.
4. **Phase 5 — Research agent:** source adapters, dated/source-linked evidence, structured JSON schema, validation and explicit unavailable states.
5. **Phase 6 — PDF:** complete executive summary, per-stock condition checklist and metrics, source links, data-quality and zero-match pages.
6. **Phase 7 — Telegram:** text plus document, retry/backoff, delivery ledger and duplicate prevention.
7. **Phase 8 — Dashboard:** authenticated pages backed by real Supabase records, no fabricated data.
8. **Phase 9 — Automation:** holiday-aware gating, manual run, run lock, monitoring and failure notifications.
9. **Phase 10 — Verification/deployment:** automated tests, deployment checklist, environment setup and live verification only after credentials and target accounts are configured.

## 7. Baseline test result

Command: `python -m pytest -q` from the extracted project root.

**Result:** 1 passed.

This confirms only the existing insufficient-history test. It does not validate the VCP formula, market data coverage, database, news, PDF, Telegram, dashboard or scheduled execution.

## 8. Phase 1 completion decision

Phase 1 repository inspection and architecture documentation are complete. No production implementation has been changed in this phase. The next engineering phase is Phase 2: universe and market-data foundation.
