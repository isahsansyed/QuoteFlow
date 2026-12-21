# QuoteFlow — Client Quote & Booking Operations

I'm **Syed Ahsan Ali Shah**, an AI engineer based in Islamabad, and I built QuoteFlow because I was tired of running my own client work out of WhatsApp chats, a spreadsheet, and my memory.

Quotes buried in chat threads. Prices retyped and recalculated by hand — and sometimes wrong. No clear answer to "did I send that quote? Was it approved? When does it expire?" Client details scattered across three places, bookings I had to double-check so I wouldn't double-book myself, follow-ups quietly slipping. And one fear sitting over all of it: an AI confidently inventing a price and sending it to a client.

So I built one dashboard for the whole mess. QuoteFlow is the internal tool I run my n8n AI automation practice on: my service rate card, client records, quotes, bookings, and follow-ups in one place.

- **Live demo:** https://quoteflow-wwss.onrender.com/ — a fully interactive demo with fictional sample data (see [Demo mode](#demo-mode-public) below). It's on a free host, so the first load after a quiet period can take about a minute.
- **My portfolio:** https://isahsansyed.github.io/portfolio/

I built the first version with **Google AI Studio** and n8n workflows, then hardened it step by step: a demo-safe public mode, consistent date formatting, unique sequential IDs, truthful integration statuses, copy/empty-state fixes, mobile responsiveness, and final polish. This README is my own runbook for how it works, how I deploy it, and what I still need to fix before I'd call it production.

> I calculate every quote from a fixed service rate card — line items, tax, discount, and delivery estimates — never from a language model's imagination. My AI assistant helps with summaries and drafts, and nothing external (email, calendar event, workflow call) goes out without my explicit confirmation in live mode.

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

I keep demo mode **on by default**, and it's what I run on every public deployment. This is the version you'll see at the live demo link above.

- Visitors see fictional seed data only (all sample client emails use `.example` domains). No real client data, keys, webhook URLs, or spreadsheet IDs are exposed.
- Interactions (create quote/client/booking, sync, send proposal) run in a **browser-session sandbox** and open simulation previews that state plainly that no real email, calendar event, record, document, or workflow call will be made.
- Write/action API routes are blocked server-side in demo mode (403), not just hidden in the UI.
- A banner marks the demo on every page, with a **Reset demo** button that restores the exact seed data.
- Integration statuses read **Demo Mode**; no live connection is checked or called.

## Live mode (owner use)

When I'm using QuoteFlow for my own real work, live mode turns on only when **all** of the following are true:

1. `DEMO_MODE=false` on the server, and
2. `ADMIN_API_KEY` is set on the server, and
3. The request carries a matching `X-Admin-Key` header (entered in Settings as the Runtime Admin Header).

Anything else falls back to demo-safe behavior — that's deliberate, so I can never accidentally expose my real workspace. In live mode I use the same UI on my real data, external-action checkboxes default **off**, and actions whose integration isn't configured (or is in connection error) are disabled with a plain-language reason.

> **I never set `DEMO_MODE=false` on a public deployment, and neither should you.** Public = demo mode, always. I run live mode only on a private, owner-only deployment.

## Tech stack

- **Frontend:** React 19, React Router, TanStack Query, Tailwind CSS 4, Recharts, Lucide icons, Vite 8
- **Backend:** Node.js + Express 4 (`server.ts` + `server/`), Zod validation, dotenv
- **AI/automation:** n8n webhook workflow (assistant, Gmail/Calendar actions, market research), Google Gemini (`@google/genai`), Tavily (optional direct fallback)
- **Google Workspace:** Sheets, Docs (proposal template), Calendar, Gmail via service account and/or the n8n workflow
- **Language:** TypeScript throughout

## How I run it locally

Prerequisites: Node.js (a current LTS; the production start script runs `server.ts` directly, which needs a Node version with built-in TypeScript type-stripping, i.e. 22.6+/23+ — or use the `tsx`-based dev script) and npm.

```bash
npm install
cp .env.example .env   # then fill in values as needed; demo mode needs none
npm run dev            # tsx server.ts — API + Vite dev middleware, default http://localhost:3000
```

With no `.env` changes, I get demo mode with sample data — that's the safest way for you to explore it too.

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

I copy `.env.example` to `.env` locally; on a host, I set these in the host's environment settings. **I never commit a filled `.env`** (it's gitignored), and neither should you. Every secret value below is a placeholder — I keep my real values only in my server environment.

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

I keep all integration credentials **server-side only**. My frontend never receives keys, webhook URLs, or spreadsheet IDs, and I designed the status page so it never prints them either.

| Integration | How it connects | Notes |
| --- | --- | --- |
| Google Sheets | Service account + `GOOGLE_SPREADSHEET_ID` | Client/quote/service data source and sync target in live mode. Share the sheet with the service-account email. |
| n8n | `N8N_WEBHOOK_URL` (+ optional `N8N_API_KEY`) | Runs the AI assistant workflow and delegated actions (Gmail send, calendar creation, market research). The Integrations page can probe the webhook; **Connected** requires that probe to succeed. |
| Gmail | Through the n8n workflow | Proposal emails are sent only after my confirmation; status mirrors the n8n probe. |
| Google Calendar | Direct (`GOOGLE_CALENDAR_ID` + service account) or through n8n | Booking events created only after confirmation. |
| Google Docs | Service account + `GOOGLE_PROPOSAL_TEMPLATE_ID` | Proposal document generation from a template. |
| AI provider (Gemini) | `GEMINI_API_KEY` direct, or the model inside n8n | Assistant replies; demo mode uses a local assistant over sample data. |
| Tavily | `TAVILY_API_KEY` direct, or through n8n | Optional market-rate research for quote adjustments. |

**Where I have to be honest:** I've implemented and tested the integration status logic (Demo Mode / Not configured / Checking… / Connected-after-probe / Connection error) with blank and failing configuration, but I still need to verify end-to-end **Connected** behavior against my real n8n/Google credentials before I rely on it for client work. I never point my public demo at a live sheet or workflow.

## Data storage

- Live-mode records (services, clients, quotes, bookings, settings, activity) persist to **`data/store.json`** on the server filesystem, written atomically (temp file + rename), with in-memory fallback if the file cannot be read/written. The `data/` directory is gitignored.
- Google Sheets can act as the synced data source in live mode when configured.
- Demo mode never writes to the store or Sheets: visitor changes live in the browser session sandbox and reset to seed data.
- IDs (quotes, clients, services, bookings) are generated from monotonic high-water marks so they are unique and sequential within the store.

Because `data/store.json` is a local file, I know a host with an ephemeral filesystem will lose my live data on redeploy/restart unless I attach a persistent volume. I back it up before upgrades (see below), and it's on my production TODO list.

## Deployment

I deploy QuoteFlow on a **Node host** because it has an Express API server — static-only hosting such as GitHub Pages won't run it. My public demo runs on Render's free tier; here's exactly how I set it up, and how I'd deploy it anywhere.

1. I pick a Node-capable host (Render for my public demo; a VPS, Railway, Fly.io, or similar would work) and connect this repository.
2. I set environment variables on the host:
   - Public demo: `DEMO_MODE=true`, `NODE_ENV=production`, and **no** live credentials needed. Do not set `ADMIN_API_KEY`/`DEMO_MODE=false` on the public deployment.
   - My private live instance: `DEMO_MODE=false`, a strong `ADMIN_API_KEY`, my integration credentials, `ALLOWED_ORIGINS`/`APP_URL` set to my domain, and a persistent volume for `data/` while I rely on the file store.
3. My build and start commands on Render are:
   - Build: `npm ci --include=dev && npm run build` (the `--include=dev` matters — Vite is a devDependency, and production installs skip dev packages, which breaks the build)
   - Start: `npm start`
   - Env: `DEMO_MODE=true`, `NODE_ENV=production`, `NODE_VERSION=22`, and no API keys at all on the public demo. I don't set `PORT` — Render injects it and my server honors it.
   On any other host I use the equivalent: `npm ci --include=dev`, `npm run build`, then `NODE_ENV=production npm start`.
4. I put HTTPS in front (host-provided TLS or a reverse proxy) and then verify as an anonymous visitor: demo banner + sample data on the public URL, integration statuses truthful, no owner fields visible, mobile layout intact. I did exactly this check on my live demo before sharing the link.

## My security checklist

- [ ] Secrets only in server environment variables / host secret store — never in frontend code, never committed. `.env` is gitignored; `.env.example` contains placeholders only.
- [ ] Public deployment runs `DEMO_MODE=true`; live mode only on a private deployment.
- [ ] My `ADMIN_API_KEY` is long, random, and I rotate it if it may have been exposed. I know the limitation: my live-mode auth is a **single shared admin key**, not per-user login — so I treat my live URL as owner-only.
- [ ] I restrict `ALLOWED_ORIGINS` to my real frontend origin(s) in production.
- [ ] I protect my n8n webhook (unguessable URL and/or an `N8N_API_KEY` check in the workflow), and I scope my Google service account to only the sheet/template/calendar it needs.
- [ ] I keep rate limiting enabled on the API (`RATE_LIMIT_*`) and tune it for my traffic.
- [ ] My demo seed data stays fictional (`.example` emails); I never seed a public demo from my real records.

## What I still need to fix before calling it production

I'm honest about this part: QuoteFlow is my internal tool and a public demo today, not a multi-user product. These are the gaps I need to close before I'd trust a live instance with real client data at scale:

- [ ] Proper user authentication (login, sessions, per-user accounts) instead of a single admin key.
- [ ] Durable database (e.g. PostgreSQL) instead of the `data/store.json` file store, with migrations.
- [ ] Automated backups of the store/Sheets data and a tested restore.
- [ ] Monitoring/alerting and structured logging (currently console logging only).
- [ ] End-to-end verification of every integration with my real credentials (n8n probe → Connected, Sheets read/write, Gmail send, Calendar event, Docs proposal).
- [x] Dependency lockfile committed and install friction cleaned up — I fixed the esbuild/react-is peer issues and committed `package-lock.json`, and I verified a clean-clone `npm ci` + build before merging.
- [ ] Audit-log review UI and retention policy for live mode.

## How I back up and roll back

- **Code:** every release state of mine is a Git commit, and I tag known-good states before merging or deploying — my Steps 1–3 checkpoint is tagged in this repo. If a deploy goes wrong, I redeploy the previous tag/commit; a bad merge I revert without rewriting history.
- **Data:** I copy `data/store.json` (and export my Google Sheet) before upgrades or host changes; I restore by placing the file back while the server is stopped.
- **Config:** I keep a private record of which env vars are set on each deployment — names only in shared docs, values in my password manager.

## Where QuoteFlow stands today

I built QuoteFlow iteratively, in seven deliberate steps: demo-safe public mode, consistent date formatting, unique sequential IDs with coherent seed data, truthful integration status, copy and empty-state fixes, mobile responsiveness, and final polish. I merged it to `main` only after a final test pass, and I verified the live demo as an anonymous visitor before sharing the link.

What it is: my working internal tool and a public interactive demo. What it isn't — yet: a multi-tenant SaaS product where other freelancers sign up with their own accounts. That's a future phase I'll only start if real demand shows up. No client data is used anywhere in the public demo.

If your quoting and bookings still live in WhatsApp threads and spreadsheets, this is exactly the kind of system I build for service businesses. You can try my demo above, see my portfolio, or just reach out.

— **Syed Ahsan Ali Shah**, AI Engineer, Islamabad
Portfolio: https://isahsansyed.github.io/portfolio/
