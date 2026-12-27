# VCP Intelligence — Simple Deployment Guide

This guide is written for someone who does not want to write code. You will deploy the dashboard on Vercel. The Python scanner runs on GitHub Actions because scanning thousands of symbols and producing reports is a long-running background job, not a suitable Vercel web request.

## Accounts required once

- GitHub: stores source and runs the scheduled scanner.
- Vercel: hosts the website.
- Supabase: database, login and private PDF storage.
- Telegram bot: delivers the morning report.
- Google AI Studio API key: optional; enables Gemini research.

Vercel alone cannot host this complete scheduled Python workflow reliably on its free tier. GitHub Actions is the free background runner. Its scheduled start is best-effort, not a hard real-time 09:30:00 guarantee.

## Step 1 — Put the project on GitHub

1. Download and extract the project ZIP.
2. Open GitHub and create a **new private repository** named `vcp-intelligence`.
3. Upload the extracted project files and folders to the repository root. Do not upload only the ZIP file.
4. Confirm that the repository root contains `.github`, `scanner`, `supabase`, `tests`, `web`, `requirements.txt` and `README.md`.
5. In GitHub, open **Settings → Actions → General → Workflow permissions**. Allow the required workflow permissions. The dashboard dispatch token must have Actions: write permission on this repository.

## Step 2 — Create the Supabase database

1. Create a Supabase project.
2. Open **SQL Editor → New query**.
3. Open `supabase/schema.sql` from this project, copy all its contents, paste into the SQL editor and press **Run**.
4. Open **Project Settings → API** and copy the Project URL, anon/publishable key and service-role key.
5. Open **Authentication → Users** and create your own email/password user.
6. Keep the service-role key private. It is only for the GitHub scanner secret, never for browser-visible variables.

## Step 3 — Create your Telegram bot

1. In Telegram, open the verified `@BotFather`.
2. Send `/newbot`, follow its prompts and copy the bot token.
3. Add the bot to the private group/channel where reports should arrive. Give it permission to send messages and documents.
4. Obtain the destination chat ID. Save both values privately. Never paste them into public code or a public repository.

Telegram is required for successful delivery. Gemini is optional; without a Gemini key, the report can still include discovered headlines but research depth is reduced.

## Step 4 — Configure GitHub Actions secrets

In your repository, open **Settings → Secrets and variables → Actions → New repository secret** and add:

| Secret name | Value |
|---|---|
| `SUPABASE_URL` | Supabase Project URL |
| `SUPABASE_SERVICE_ROLE_KEY` | Supabase service-role key |
| `TELEGRAM_BOT_TOKEN` | BotFather token |
| `TELEGRAM_CHAT_ID` | Destination group/channel chat ID |
| `GEMINI_API_KEY` | Google AI Studio key (optional) |

Then open **Settings → Secrets and variables → Actions → Variables** and add:

| Variable name | Value |
|---|---|
| `BSE_EQUITY_CSV_URL` | Direct URL to the current official BSE equity scrip-master CSV/ZIP |
| `GEMINI_MODEL` | `gemini-2.5-flash` |
| `MIN_UNIVERSE_SIZE` | `1000` |
| `MIN_NSE_SYMBOLS` | `1000` |
| `MIN_BSE_SYMBOLS` | `1000` |

The BSE file must be a current official equity scrip master. The importer expects `Scrip Code`, `Scrip Name`, and `Security Type Flag` by default. If the file uses different column names, add `BSE_CODE_COLUMN`, `BSE_NAME_COLUMN`, and `BSE_STATUS_COLUMN` with the exact headers.

**Do not guess a BSE download URL.** BSE documents the standardized master format and field names, but a stable public direct-download URL is not guaranteed. If you cannot obtain an official file URL, the NSE-only run will be marked incomplete and must not be represented as a complete NSE+BSE scan.

## Step 5 — Deploy the dashboard on Vercel

1. Open Vercel and choose **Add New → Project**.
2. Import the private `vcp-intelligence` GitHub repository.
3. Set **Root Directory** to `web`.
4. Framework should be detected as **Next.js 16**. Node.js 20.9+ is required; Node 22 is recommended.
5. Add these Environment Variables for Production:

| Variable | Value |
|---|---|
| `NEXT_PUBLIC_SUPABASE_URL` | Same Supabase Project URL |
| `NEXT_PUBLIC_SUPABASE_ANON_KEY` | Supabase anon / publishable key |
| `GITHUB_ACTIONS_TOKEN` | Fine-grained GitHub token with Actions: write on this repository |
| `GITHUB_OWNER` | Your GitHub username or organization |
| `GITHUB_REPO` | `vcp-intelligence` |
| `GITHUB_REF` | `main` |
| `ADMIN_EMAILS` | Your Supabase login email |

6. Click **Deploy**.
7. Open the website URL and sign in with the Supabase Auth user created in Step 2.

## Step 6 — Test before relying on the daily scan

1. In GitHub, open **Actions → VCP Intelligence Daily Scan → Run workflow**.
2. Choose the `main` branch and run with universe refresh enabled.
3. Open the run and inspect its log and uploaded artifact.
4. Confirm the report is delivered to Telegram.
5. Open the Vercel dashboard and confirm the scan appears.
6. Verify that NSE and BSE symbol counts are credible and that scan status is `COMPLETED`, not `INCOMPLETE`.

The scheduled workflow is configured for 09:30 Asia/Kolkata, Monday–Friday. GitHub may delay scheduled starts. The scanner uses the previous completed trading session and never treats the current incomplete daily candle as the official close.

## Production checks that cannot be skipped

- **Original VCP equivalence:** compare all ten booleans and intermediate values with the original scanner for a known stock/date. See `docs/FORMULA_VALIDATION.md`.
- **BSE coverage:** configure a verified official current BSE scrip master. No fabricated or guessed source is used.
- **Holiday calendar:** update `data/market_holidays.csv` for the current exchange calendar. A stale file can cause false freshness failures or incorrect shortened-week handling.
- **Yahoo Finance:** yfinance is an unofficial community library. Its own project states Yahoo Finance data is intended for personal use. Review Yahoo's terms before any commercial/customer-facing use; do not assume a free data source grants redistribution rights.
- **Research coverage:** free RSS is not a complete official exchange-filings feed. Missing disclosures must be treated as unknown, not as evidence that no event exists.
- **Reliability:** complete at least ten consecutive market-session dry runs and investigate every incomplete status before using results operationally.

## If you only want to do the Vercel part

You can perform Step 5 yourself after the GitHub and Supabase setup is complete. There is no safe way for a Vercel deployment alone to create your private database, obtain Telegram credentials, configure a complete BSE universe and run a full Python scan without those external accounts and permissions.
