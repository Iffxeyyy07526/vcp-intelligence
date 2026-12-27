# VCP Intelligence

Automated Indian equity screening and research platform. Python owns all market-data ingestion and deterministic technical calculations; Gemini is used only to summarise retrieved source material. The Next.js dashboard reads authenticated Supabase data.

## Current implementation status

Implemented in this repository:
- TejHQ hybrid NSE/BSE EOD provider: historical adjusted Parquet backfill plus exchange-wide keyless snapshots for the publication gap; requests are paced and retried within documented free-tier limits.
- Exchange-qualified NSE/BSE symbol universe built from TejHQ full-market snapshots; Yahoo-style tickers are retained only as display/mapping identifiers.
- Supabase daily and completed-weekly OHLCV persistence with bounded, idempotent batches and retry logging.
- Completed daily-candle gate and holiday-aware Friday-week completion when the operator-maintained holiday file is populated.
- Ten deterministic VCP predicates with independent unit tests.
- Public RSS/Google News discovery and Gemini structured research with evidence URLs checked against retrieved source URLs.
- Supabase schema for stocks, symbol mappings, OHLCV, scans, conditions, news, research, reports, logs, settings and delivery.
- PDF generation, private Supabase Storage upload, Telegram message/document delivery and per-run duplicate suppression.
- Authenticated Next.js dashboard pages for overview, history, stock details, news, reports, monitoring and settings; manual scan dispatch is admin-email restricted.
- GitHub Actions scheduled workflow and manual workflow dispatch.

**Not yet verified as production-live:** the original scanner's DSL equivalence, full BSE universe acquisition, exchange holiday dataset completeness, actual NSE/BSE Yahoo Finance ticker coverage, third-party account credentials, Vercel deployment, GitHub workflow execution, Supabase policies/storage and Telegram delivery. Do not mark the service production-ready until the deployment checklist below passes.

## Architecture

```text
GitHub Actions (09:30 Asia/Kolkata weekdays)
  -> exchange universe refresh (NSE CSV + configured BSE scrip master)
  -> expected last completed exchange session
  -> Supabase OHLCV cache / incremental yfinance fetch
  -> deterministic 10-condition VCP engine
  -> Supabase scan + condition-level results
  -> qualifying stocks only
  -> RSS source discovery -> Gemini evidence-bound research
  -> PDF -> private Supabase Storage -> Telegram
  -> authenticated Next.js dashboard on Vercel
```

The scheduler is not a hard real-time system. GitHub Actions can delay scheduled jobs. It is configured with the Asia/Kolkata timezone at 09:30 on weekdays; actual start and completion timestamps are recorded in the execution manifest. The scanner excludes the scan-date daily candle and uses the last expected completed session. TejHQ keyless snapshot and Parquet coverage must be treated as provisional until corporate-action adjustment continuity and the complete exchange universe have been independently validated.

## Local setup

Python 3.11 is the workflow runtime. The dashboard uses Next.js 16.5.3 and React 19.3.1 on Node.js 20.9+ (Node 22 recommended).

```bash
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
cp .env.example .env
```

Set environment variables in `.env` (never commit it). Apply `supabase/schema.sql` in the Supabase SQL editor. Create a Supabase Auth user for dashboard access.

### Exchange universe

NSE universe is refreshed from the official `EQUITY_L.csv` source configured by `NSE_EQUITY_CSV_URL` (default set in `.env.example`). The importer includes NSE `EQ` and `BE` series.

BSE needs a current official standardized equity scrip master CSV or ZIP. Set `BSE_EQUITY_CSV_URL` to the authorized downloadable file and confirm its columns. Defaults match the BSE standardized security-master format:
- `Scrip Code`
- `Scrip Name`
- `Security Type Flag` (`EQ`)

If BSE is not configured or either exchange source fails, the scan is explicitly `INCOMPLETE`. The importer does not guess undocumented BSE endpoints. The included `data/universe.csv` has only five starter examples and is **not** a production universe.

```bash
python -m scanner.run --refresh-universe --universe data/universe.csv --out output
```

For a deterministic date test:

```bash
python -m scanner.run --as-of 2026-12-28 --force
```

`--as-of` is for controlled tests only. It does not recreate historical vendor snapshots; yfinance may revise historical bars.

## Holiday calendar

Populate `data/market_holidays.csv` with columns `date,exchange,description`. Use exchange values `NSE`, `BSE`, or `ALL`. The scanner uses this file to determine the last expected completed session and to recognize shortened holiday weeks. An empty or stale holiday file can cause false data-staleness failures or incorrect weekly-bar completion. Maintain it from the current official exchange calendars before unattended operation.

## Secrets and configuration

### GitHub repository secrets
- `SUPABASE_URL`
- `SUPABASE_SERVICE_ROLE_KEY` (scanner only; never use as a `NEXT_PUBLIC_` variable)
- `TELEGRAM_BOT_TOKEN`
- `TELEGRAM_CHAT_ID`
- `GEMINI_API_KEY` (optional; without it research falls back to headlines only)

### GitHub repository variables
- `BSE_EQUITY_CSV_URL` (required for complete NSE + BSE universe coverage)
- `BSE_CODE_COLUMN`, `BSE_NAME_COLUMN`, `BSE_STATUS_COLUMN` if the supplied master differs from defaults
- `GEMINI_MODEL` (default `gemini-2.5-flash`)
- `NEWS_RSS_URLS` (comma-separated additional permitted RSS feeds)

### Vercel environment variables
- `NEXT_PUBLIC_SUPABASE_URL`
- `NEXT_PUBLIC_SUPABASE_ANON_KEY`
- `GITHUB_ACTIONS_TOKEN` (fine-grained GitHub token with Actions: write on this repository)
- `GITHUB_OWNER`
- `GITHUB_REPO`
- `GITHUB_REF` (default `main`)
- `ADMIN_EMAILS` (comma-separated dashboard accounts allowed to dispatch scans)

Never expose `SUPABASE_SERVICE_ROLE_KEY`, `TELEGRAM_BOT_TOKEN`, `GEMINI_API_KEY`, or `GITHUB_ACTIONS_TOKEN` to browser code.

## Vercel dashboard

```bash
cd web
npm install
npm run build
```

Deploy the `web/` directory as the Vercel project root. Configure the environment variables above. Dashboard access requires Supabase email/password authentication. Add only intended users to Supabase Auth; manual scan dispatch additionally checks `ADMIN_EMAILS`.

## Formula transcription and unresolved equivalence

All ten predicates are implemented as transcribed in `CLAUDE_MASTER_PROMPT.md` and the supplied project description:

1. Weekly EMA(13) > Weekly EMA(26)
2. Weekly EMA(26) > Weekly SMA(50)
3. Weekly SMA(40) > Weekly SMA(40), 5 completed weeks ago
4. Daily Close >= rolling 50-week minimum of (Weekly Low × 1.3)
5. Daily Close >= rolling 50-week maximum of (Weekly High × 0.75)
6. Daily EMA(13), 20 trading sessions ago > Weekly EMA(26), 20 completed weeks ago
7. Weekly SMA(40), 5 weeks ago > Weekly SMA(40), 10 weeks ago
8. Daily Close > Daily SMA(50)
9. ((Weekly WMA(8) − Weekly SMA(8)) × 6) / 29 < 0.5
10. Daily Close > 10

Interpretations requiring original-scanner validation:
- Conditions 4 and 5 interpret `Weekly Min(50, Weekly Low × 1.3)` and `Weekly Max(50, Weekly High × 0.75)` as rolling minimum/maximum after applying the multiplier to each weekly bar.
- Condition 6 compares daily EMA lagged by 20 trading bars with weekly EMA lagged by 20 completed weekly bars.
- WMA uses linearly increasing weights (oldest=1, newest=window size).
- Weekly bars are Friday-labelled. A shortened week is treated as complete only when all remaining weekdays through Friday are present in the configured holiday file.
- EMA uses pandas `ewm(span=n, adjust=False)`; this may differ from the original scanner DSL's initialization convention.

The automated tests validate the written operators and data transformations, not equivalence with the unavailable original scanner. Obtain a known stock/date output from the original scanner and compare all ten booleans and intermediate indicator values before using this system for decisions.

## Research limitations

Agent 2 only researches stocks with 10/10 technical matches. It searches Google News RSS plus configured feeds for company news, exchange-domain disclosures, financial results, promoter holdings, bulk/block deals, regulatory and management developments. Each retained item carries a URL and publication date when available. Gemini output is schema-constrained and evidence URLs are retained only if they exactly match retrieved source URLs.

This is **not a complete official exchange filing feed**. Public RSS discovery can miss announcements and does not guarantee coverage of NSE/BSE filings, promoter changes, institutional flows, bulk/block deals, legal matters or earnings calendars. Where official data products are subscription-gated, do not claim free completeness. Report missing evidence as unknown, not as “no news”.

## Tests

```bash
python -m pytest -q
```

Tests cover each predicate independently, WMA weighting, weekly OHLCV resampling, incomplete daily candle exclusion, holiday-shortened week completion, insufficient history, missing data, Telegram missing credentials and PDF generation including zero matches and source-backed research.

## Deployment checklist

- [ ] Verify original scanner output for a known stock/date and every intermediate metric.
- [ ] Configure and verify the current official BSE equity master CSV/ZIP.
- [ ] Compare NSE/BSE symbol universe counts and sample ticker mappings against exchange masters.
- [ ] Populate and review current NSE/BSE trading holidays.
- [ ] Run a full-universe dry run and inspect every symbol failure reason.
- [ ] Apply Supabase schema; verify RLS and private Storage policies.
- [ ] Create Supabase Auth users; test dashboard access and admin allowlist.
- [ ] Configure GitHub secrets/variables and run `workflow_dispatch`.
- [ ] Verify Telegram document delivery and duplicate suppression.
- [ ] Deploy Vercel and verify authenticated dashboard, manual trigger and signed report downloads.
- [ ] Run at least 10 consecutive market sessions with monitoring before operational reliance.

## Disclosures

TejHQ is a third-party EOD provider; coverage, accuracy, history and availability are not guaranteed. Its free endpoint is rate-limited, and its terms require separate permission for commercial redistribution. Free RSS is not comprehensive corporate research. This product is an informational screening tool, not investment advice or a buy/sell signal. Historical results do not establish future performance.

### Official exchange source references

- [BSE standardized security master file format](https://www.bseindia.com/markets/MarketInfo/DownloadAttach.aspx?attachedId=e99e2ca5-95d7-4173-83da-7774412bbb2d&id=20220531-44) documents the Scrip Code, Scrip Name and Security Type Flag fields used by the importer.
- [NSE corporate data subscription](https://betanseapi.nseindia.com/static/market-data/corporate-data-subscription) describes subscription-based corporate announcement, financial-results and shareholding data products.
- [BSE information products tariff sheet](https://www.bseindia.com/downloads1/Information_Products_Pricing_Sheet.pdf) describes BSE corporate-data products.

These references explain why a zero-cost RSS research layer must not be represented as complete official filing coverage.


## Beginner-friendly deployment

Follow [`DEPLOYMENT_GUIDE_SIMPLE.md`](DEPLOYMENT_GUIDE_SIMPLE.md) for exact GitHub, Supabase, Telegram and Vercel setup steps. The Vercel project root is `web`; the Python scanner runs in GitHub Actions.

## Automated exchange-universe builder

Before the scheduled scan, `--refresh-universe` now builds the symbol universe from:
- NSE main-board equity security master (eligible equity series).
- NSE SME equity security master.
- BSE active Equity segment security-list endpoint.

The normalized `data/universe.csv` includes exchange, symbol, company name, series,
ISIN, source and suggested Yahoo Finance ticker (`.NS` / `.BO`). The same refresh
feeds the yfinance market-data scanner. BSE/NSE endpoints are public exchange
interfaces and may throttle or change; a failed source is reported as an incomplete
universe, never silently marked as full coverage. Individual Yahoo ticker availability
and five-year price history are validated during the scan.

No NSE/BSE URL variables are required for the normal configuration. The optional
`NSE_EQUITY_CSV_URL` and `BSE_EQUITY_CSV_URL` variables are only for overrides.
