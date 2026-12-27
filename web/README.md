# VCP Intelligence Dashboard

Deploy this directory as the Vercel project root. Framework: Next.js. Runtime: Node.js 20.9 or newer (Node 22 recommended).

Required environment variables:
- `NEXT_PUBLIC_SUPABASE_URL`
- `NEXT_PUBLIC_SUPABASE_ANON_KEY`
- `GITHUB_ACTIONS_TOKEN`
- `GITHUB_OWNER`
- `GITHUB_REPO`
- `GITHUB_REF`
- `ADMIN_EMAILS`

The Python scanner is not hosted by this Next.js deployment. It runs from the repository root through `.github/workflows/daily-vcp.yml` on GitHub Actions. See [`../DEPLOYMENT_GUIDE_SIMPLE.md`](../DEPLOYMENT_GUIDE_SIMPLE.md).
