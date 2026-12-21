# QuoteFlow — Client Quote & Booking Operations

QuoteFlow is the internal client-operations app built by **Syed Ahsan Ali Shah** (AI Engineer, Islamabad) to run his AI automation service: services and pricing, client records, quotes, bookings, and follow-ups in one place instead of scattered chats and spreadsheets.

- Portfolio: https://isahsansyed.github.io/portfolio/
- Public version: an **interactive demo with fictional sample data** (see [Demo mode](#demo-mode-public) below). The demo link is shared from the portfolio/LinkedIn once a deployment is verified; this README intentionally does not hardcode a deployment URL.

> Quotes are calculated from a fixed service rate card — line items, tax, discount, and delivery estimates — not invented by a language model. The AI assistant helps with summaries and drafts, and external actions (email, calendar events, workflow calls) require explicit confirmation in live mode.

## Features

- **Dashboard** — quote pipeline summary, approved revenue, upcoming bookings, recent activity, and revenue/status charts.
- **Service rate card** — services with unit, base rate (USD), minimum units, tax rate, and typical duration.
- **Quote Builder** — pick a client (or add one inline), pick a service, set units/discount/market adjustment, and get a calculated subtotal, tax, total, and validity date. Optional live actions (proposal email, Sheets/n8n dispatch) are off by default and gated on integration status.
- **Quotes pipeline** — draft → sent → approved, table and Kanban views, search/filter, proposal state per quote.
- **Clients** — client records with contact details, timezone, currency, and status.
- **Bookings** — bookings list plus a month calendar view; optional calendar-event creation in live mode.
- **AI Assistant** — chat panel/page for pipeline summaries and drafting help. In demo mode it answers locally from the sample data; in live mode it runs through the configured n8n workflow / AI provider.
- **Integrations page** — truthful status for Google Sheets, n8n, Gmail, Google Calendar, the AI provider, Google Docs, and Tavily. A status only reads **Connected** after a successful probe; configuration alone shows **Checking… / Not checked yet**, and a failed probe shows **Connection error**.
- **Settings** — workspace/integration configuration summary (owner-only fields are hidden in demo mode).
- **Responsive UI** — works on phone, tablet, and desktop; wide tables scroll inside their container with a pinned first column.

## Demo mode (public)

Demo mode is **on by default** and is what any public deployment must run.

- Visitors see fictional seed data only (all sample client emails use `.example` domains). No real client data, keys, webhook URLs, or spreadsheet IDs are exposed.
- Interactions (create quote/client/booking, sync, send proposal) run in a **browser-session sandbox** and open simulation previews that state plainly that no real email, calendar event, record, document, or workflow call will be made.
- Write/action API routes are blocked server-side in demo mode (403), not just hidden in the UI.
- A banner marks the demo on every page, with a **Reset demo** button that restores the exact seed data.
- Integration statuses read **Demo Mode**; no live connection is checked or called.

## Live mode (owner use)

Live mode is enabled only when **all** of the following are true:

1. `DEMO_MODE=false` on the server, and
2. `ADMIN_API_KEY` is set on the server, and
3. The request carries a matching `X-Admin-Key` header (entered in Settings as the Runtime Admin Header).

Anything else falls back to demo-safe behavior. In live mode the same UI operates on real data, external-action checkboxes default **off**, and actions whose integration is not configured (or in connection error) are disabled with a plain-language reason.

> **Never set `DEMO_MODE=false` on a public deployment.** Public = demo mode, always. Run live mode only on a private/owner-only deployment.

## Tech stack

- **Frontend:** React 19, React Router, TanStack Query, Tailwind CSS 4, Recharts, Lucide icons, Vite 8
- **Backend:** Node.js + Express 4 (`server.ts` + `server/`), Zod validation, dotenv
- **AI/automation:** n8n webhook workflow (assistant, Gmail/Calendar actions, market research), Google Gemini (`@google/genai`), Tavily (optional direct fallback)
- **Google Workspace:** Sheets, Docs (proposal template), Calendar, Gmail via service account and/or the n8n workflow
- **Language:** TypeScript throughout

## Getting started (local)

Prerequisites: Node.js (a current LTS; the production start script runs `server.ts` directly, which needs a Node version with built-in TypeScript type-stripping, i.e. 22.6+/23+ — or use the `tsx`-based dev script) and npm.

```bash
npm install
cp .env.example .env   # then fill in values as needed; demo mode needs none
npm run dev            # tsx server.ts — API + Vite dev middleware, default http://localhost:3000
```

With no `.env` changes, the app starts in demo mode with sample data — that is the safest way to explore it.

### Scripts (from `package.json`)

| Command | What it does |
| --- | --- |
| `npm run dev` | Run the server with `tsx` (development; Vite middleware serves the frontend with HMR) |
| `npm run build` | Production frontend build into `dist/` (Vite) |
| `npm start` | Run `node server.ts`; with `NODE_ENV=production` it serves the built `dist/` plus the API |
| `npm run preview` | Vite preview of the frontend build only (no API server) |
| `npm run lint` | TypeScript typecheck (`tsc --noEmit`) |
| `npm run clean` | Remove `dist/` and `server.js` |

Production run:

```bash
npm install
npm run build
NODE_ENV=production npm start
```

The server listens on `PORT` (falling back to `APP_PORT`, then `3000`) and host `0.0.0.0` (overridable with `--port` / `--host` CLI flags).

## Environment variables

Copy `.env.example` to `.env` for local use; on a host, set these in the host's environment settings. **Never commit a filled `.env`** (it is gitignored). All secret values below are placeholders — keep real values only in your server environment.

| Variable | Purpose | Needed for |
| --- | --- | --- |
| `DEMO_MODE` | `true` (default) = public interactive demo. `false` enables live mode only together with `ADMIN_API_KEY` + `X-Admin-Key`. | Always set explicitly on deployments |
| `ADMIN_API_KEY` | Server-side owner key for live mode. Use a long random value; rotate if exposed. | Live mode |
| `PORT` / `APP_PORT` | HTTP port (host usually injects `PORT`). | Deployment |
| `APP_ENV` | Environment name (e.g. `development`, `production`); also used by n8n host checks. | Optional |
| `APP_HOST`, `FASTAPI_PORT` | Legacy/reserved values in `.env.example`; the server binds `0.0.0.0` unless `--host` is passed. | Optional |
| `APP_URL`, `FRONTEND_ORIGIN` | Public app/frontend origin, used for CORS allow-listing. | Deployment |
| `ALLOWED_ORIGINS` | Comma-separated CORS origins. | Deployment |
| `RATE_LIMIT_WINDOW_MS`, `RATE_LIMIT_MAX_REQUESTS` | API rate limit window and max requests per window (defaults 60000 ms / 120). | Optional |
| `N8N_WEBHOOK_URL` | Server-side n8n workflow webhook (assistant, Gmail/Calendar actions, research). Never expose to the frontend. | Live integrations |
| `N8N_API_KEY` | Optional key sent as `X-N8N-API-KEY` to the webhook. | If the workflow requires it |
| `N8N_TIMEOUT_SECONDS` | Webhook call timeout (default in example: 60). | Optional |
| `GOOGLE_SERVICE_ACCOUNT_FILE` | Path to the Google service-account JSON key file (Sheets/Docs/Calendar). Alternatively `GOOGLE_SERVICE_ACCOUNT_JSON` with the inline JSON (supported in code). | Sheets/Docs/Calendar |
| `GOOGLE_SPREADSHEET_ID` | Spreadsheet used as the Sheets data source/sync target. | Sheets |
| `GOOGLE_PROPOSAL_TEMPLATE_ID` | Google Docs proposal template ID. | Docs proposals |
| `GOOGLE_CALENDAR_ID` | Calendar for booking events. | Calendar |
| `GEMINI_API_KEY` | Direct Gemini access for the assistant (otherwise the model runs inside n8n). | Optional |
| `TAVILY_API_KEY` | Direct Tavily market-research fallback (otherwise routed via n8n). | Optional |
| `SHEETS_CACHE_TTL_MS` | Sheets read cache TTL (supported in code; not in `.env.example`). | Optional |
| `NODE_ENV` | Set to `production` for production serving of `dist/`. | Deployment |

## Integrations

All integration credentials live **server-side only**. The frontend never receives keys, webhook URLs, or spreadsheet IDs.

| Integration | How it connects | Notes |
| --- | --- | --- |
| Google Sheets | Service account + `GOOGLE_SPREADSHEET_ID` | Client/quote/service data source and sync target in live mode. Share the sheet with the service-account email. |
| n8n | `N8N_WEBHOOK_URL` (+ optional `N8N_API_KEY`) | Runs the AI assistant workflow and delegated actions (Gmail send, calendar creation, market research). The Integrations page can probe the webhook; **Connected** requires that probe to succeed. |
| Gmail | Through the n8n workflow | Proposal emails are sent only after owner confirmation; status mirrors the n8n probe. |
| Google Calendar | Direct (`GOOGLE_CALENDAR_ID` + service account) or through n8n | Booking events created only after confirmation. |
| Google Docs | Service account + `GOOGLE_PROPOSAL_TEMPLATE_ID` | Proposal document generation from a template. |
| AI provider (Gemini) | `GEMINI_API_KEY` direct, or the model inside n8n | Assistant replies; demo mode uses a local assistant over sample data. |
| Tavily | `TAVILY_API_KEY` direct, or through n8n | Optional market-rate research for quote adjustments. |

**Honest status:** integration status logic (Demo Mode / Not configured / Checking… / Connected-after-probe / Connection error) is implemented and tested with blank/failing configuration, but end-to-end **Connected** behavior against real n8n/Google credentials still needs verification with the owner's live accounts before relying on it for client work. Do not point a public demo at a live sheet or workflow.

## Data storage

- Live-mode records (services, clients, quotes, bookings, settings, activity) persist to **`data/store.json`** on the server filesystem, written atomically (temp file + rename), with in-memory fallback if the file cannot be read/written. The `data/` directory is gitignored.
- Google Sheets can act as the synced data source in live mode when configured.
- Demo mode never writes to the store or Sheets: visitor changes live in the browser session sandbox and reset to seed data.
- IDs (quotes, clients, services, bookings) are generated from monotonic high-water marks so they are unique and sequential within the store.

Because `data/store.json` is a local file, a host with an ephemeral filesystem will lose live data on redeploy/restart unless a persistent volume is attached. Back it up before upgrades (see below), and see the production TODOs.

## Deployment

QuoteFlow needs a **Node host** (it has an Express API server) — static-only hosting such as GitHub Pages will not run it.

1. Choose a Node-capable host (e.g. a VPS, Render, Railway, Fly.io, or similar) and connect this repository or upload the code.
2. Set environment variables on the host:
   - Public demo: `DEMO_MODE=true`, `NODE_ENV=production`, and **no** live credentials needed. Do not set `ADMIN_API_KEY`/`DEMO_MODE=false` on the public deployment.
   - Private live instance: `DEMO_MODE=false`, a strong `ADMIN_API_KEY`, integration credentials, `ALLOWED_ORIGINS`/`APP_URL` set to your domain, and a persistent volume for `data/` if you rely on the file store.
3. Build and start:
   ```bash
   npm install
   npm run build
   NODE_ENV=production npm start
   ```
   (Or the host's equivalent build/start commands; the host's injected `PORT` is honored.)
4. Put HTTPS in front (host-provided TLS or a reverse proxy) and verify: demo banner + sample data on the public URL, integration statuses truthful, no owner fields visible, mobile layout intact.

## Security checklist

- [ ] Secrets only in server environment variables / host secret store — never in frontend code, never committed. `.env` is gitignored; `.env.example` contains placeholders only.
- [ ] Public deployment runs `DEMO_MODE=true`; live mode only on a private deployment.
- [ ] `ADMIN_API_KEY` is long, random, and rotated if it may have been exposed. Note the limitation: live-mode auth is a **single shared admin key**, not per-user login — treat the live URL as owner-only.
- [ ] `ALLOWED_ORIGINS` restricted to your real frontend origin(s) in production.
- [ ] n8n webhook protected (unguessable URL and/or `N8N_API_KEY` check in the workflow); Google service account scoped to only the sheet/template/calendar it needs.
- [ ] Rate limiting is enabled on the API (`RATE_LIMIT_*`); tune for your traffic.
- [ ] Demo seed data stays fictional (`.example` emails); never seed a public demo from real records.

## Production hardening TODOs

Known gaps before treating a live instance as production for real client data:

- [ ] Proper user authentication (login, sessions, per-user accounts) instead of a single admin key.
- [ ] Durable database (e.g. PostgreSQL) instead of the `data/store.json` file store, with migrations.
- [ ] Automated backups of the store/Sheets data and a tested restore.
- [ ] Monitoring/alerting and structured logging (currently console logging only).
- [ ] End-to-end verification of every integration with real credentials (n8n probe → Connected, Sheets read/write, Gmail send, Calendar event, Docs proposal).
- [ ] Dependency lockfile committed and install friction cleaned up (peer-dependency warnings on fresh install).
- [ ] Audit-log review UI and retention policy for live mode.

## Backup & rollback

- **Code:** every release state is a Git commit; tag known-good states before merging/deploying (e.g. `git tag pre-deploy-YYYY-MM-DD`). Roll back by redeploying the previous tag/commit; a bad merge can be reverted without rewriting history.
- **Data:** copy `data/store.json` (and export the Google Sheet) before upgrades or host changes; restore by placing the file back while the server is stopped.
- **Config:** keep a private record of which env vars are set on each deployment (names only in shared docs — values in your password manager).

## Project status

QuoteFlow is a working internal tool and public interactive demo, built iteratively: demo-safe public mode, consistent date formatting, unique sequential IDs and coherent seed data, truthful integration status, copy/empty-state fixes, mobile responsiveness, and this final polish/README pass. It is not a multi-tenant SaaS product, and no client data is used in the public demo.

Built by **Syed Ahsan Ali Shah** — AI Engineer. Portfolio: https://isahsansyed.github.io/portfolio/
