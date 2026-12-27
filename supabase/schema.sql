-- VCP Intelligence schema. Apply in Supabase SQL editor using a privileged role.
create extension if not exists pgcrypto;
create table if not exists public.stocks (
 id uuid primary key default gen_random_uuid(), symbol text not null, exchange text not null check(exchange in ('NSE','BSE')),
 company_name text not null, sector text, active boolean not null default true, created_at timestamptz not null default now(),
 unique(symbol,exchange)
);
create table if not exists public.stock_symbols (
 id uuid primary key default gen_random_uuid(), stock_id uuid not null references public.stocks(id) on delete cascade,
 yahoo_ticker text not null unique, valid_from date, valid_to date, verified_at timestamptz, mapping_source text
);
create table if not exists public.ohlcv_daily (
 stock_id uuid not null references public.stocks(id) on delete cascade, candle_date date not null,
 open numeric not null, high numeric not null, low numeric not null, close numeric not null, volume bigint,
 provider text not null, downloaded_at timestamptz not null default now(), primary key(stock_id,candle_date,provider),
 check(high >= low and high >= open and high >= close and low <= open and low <= close)
);
create table if not exists public.ohlcv_weekly (
 stock_id uuid not null references public.stocks(id) on delete cascade, week_ending date not null,
 open numeric not null, high numeric not null, low numeric not null, close numeric not null, volume bigint,
 provider text not null, downloaded_at timestamptz not null default now(), primary key(stock_id,week_ending,provider)
);
create table if not exists public.vcp_scans (
 run_id text primary key, scan_date date not null, status text not null, summary jsonb not null default '{}'::jsonb,
 started_at timestamptz, completed_at timestamptz, created_at timestamptz not null default now()
);
create table if not exists public.vcp_results (
 id uuid primary key default gen_random_uuid(), run_id text not null references public.vcp_scans(run_id) on delete cascade,
 scan_date date not null, symbol text not null, exchange text not null, yahoo_ticker text not null, company_name text,
 passed integer not null default 0 check(passed between 0 and 10), total integer not null default 10 check(total=10),
 eligible boolean not null default false, close numeric, as_of date, error text, conditions jsonb not null default '{}'::jsonb,
 metrics jsonb not null default '{}'::jsonb, provider text, downloaded_at timestamptz,
 unique(run_id,symbol,exchange)
);
create table if not exists public.vcp_conditions (
 id uuid primary key default gen_random_uuid(), result_id uuid not null references public.vcp_results(id) on delete cascade,
 condition_number smallint not null check(condition_number between 1 and 10), condition_key text not null,
 passed boolean not null, observed_value numeric, threshold_value numeric, details jsonb not null default '{}'::jsonb,
 unique(result_id,condition_number)
);
create table if not exists public.company_news (
 id uuid primary key default gen_random_uuid(), symbol text not null, exchange text not null, title text not null,
 url text not null unique, published_at timestamptz, summary text, source text, sentiment text, created_at timestamptz not null default now()
);
create table if not exists public.company_research (
 id uuid primary key default gen_random_uuid(), run_id text not null references public.vcp_scans(run_id) on delete cascade,
 symbol text not null, exchange text not null, payload jsonb not null, created_at timestamptz not null default now(), unique(run_id,symbol,exchange)
);
create table if not exists public.daily_reports (
 id uuid primary key default gen_random_uuid(), run_id text not null references public.vcp_scans(run_id) on delete cascade,
 report_date date not null, storage_path text, file_name text not null, checksum text, created_at timestamptz not null default now(), unique(run_id)
);
create table if not exists public.agent_logs (
 id uuid primary key default gen_random_uuid(), run_id text references public.vcp_scans(run_id) on delete cascade,
 agent text not null, level text not null, event text not null, details jsonb not null default '{}'::jsonb, created_at timestamptz not null default now()
);
create table if not exists public.system_settings (
 key text primary key, value jsonb not null, updated_at timestamptz not null default now()
);
create table if not exists public.delivery_logs (
 id uuid primary key default gen_random_uuid(), run_id text not null references public.vcp_scans(run_id) on delete cascade,
 channel text not null, status text not null, provider_message_id text, details jsonb not null default '{}'::jsonb,
 created_at timestamptz not null default now(), unique(run_id,channel)
);
create index if not exists vcp_results_scan_idx on public.vcp_results(scan_date desc,passed desc);
create index if not exists vcp_results_eligible_idx on public.vcp_results(eligible,scan_date desc);
create index if not exists news_symbol_date_idx on public.company_news(symbol,published_at desc);
create index if not exists logs_run_idx on public.agent_logs(run_id,created_at desc);
-- RLS: deny browser access by default. Use authenticated policies only after defining tenant/role rules.
do $$ declare t text; begin
 foreach t in array array['stocks','stock_symbols','ohlcv_daily','ohlcv_weekly','vcp_scans','vcp_results','vcp_conditions','company_news','company_research','daily_reports','agent_logs','system_settings','delivery_logs'] loop
  execute format('alter table public.%I enable row level security',t);
 end loop;
end $$;
-- Single-workspace dashboard: authenticated users may read research data; writes remain service-role only.
do $$ declare t text; begin
 foreach t in array array['stocks','stock_symbols','ohlcv_daily','ohlcv_weekly','vcp_scans','vcp_results','vcp_conditions','company_news','company_research','daily_reports','agent_logs'] loop
  execute format('drop policy if exists "authenticated_read" on public.%I',t);
  execute format('create policy "authenticated_read" on public.%I for select to authenticated using (true)',t);
 end loop;
end $$;
-- Private PDF bucket; service-role scanner can upload, authenticated dashboard can read via signed URLs if enabled.
insert into storage.buckets (id,name,public,file_size_limit,allowed_mime_types)
values ('vcp-reports','vcp-reports',false,20971520,array['application/pdf'])
on conflict (id) do nothing;
drop policy if exists "authenticated_read_vcp_reports" on storage.objects;
create policy "authenticated_read_vcp_reports" on storage.objects for select to authenticated using (bucket_id='vcp-reports');
