# DropShip Pro — Claude Code Instructions

## FIRST READ THIS
This project builds a Yaballe-clone SaaS for Amazon+AliExpress→eBay dropshipping automation.
Full specs, skills, and patterns are in `SKILL.md`. Read it before doing anything.

## Quick Start Commands

```bash
./scripts/dev.sh                    # API :8000 + worker + web :3000 (creates backend/.env, SQLite, demo mode)

cd backend && .venv/bin/pytest      # backend tests (fake eBay/AliExpress at HTTP level)
cd frontend && npm run typecheck && npm run build
```

## Environment Setup
`backend/.env.example` lists every backend key; `frontend/.env.example` holds only BACKEND_URL.

## Where the build differs from SKILL.md
- AliExpress -> eBay only so far. No Amazon code.
- No Redis/BullMQ (BullMQ is Node only): `python -m jobs.worker` polls the database. Run exactly one.
- Auth is an httpOnly JWT cookie set by FastAPI; the browser reaches the API through the Next.js `/api` rewrite.
- Prices: `services/pricing.py` solves for eBay fees. The 2.9% + $0.30 payment fee in SKILL.md no longer exists.
- No stealth browser bot: accounts without API access use the CSV export for Seller Hub.
- Tables are created on startup (`create_all`); add migrations before changing a schema that holds real data.

## Rules that protect money (keep the tests for them)
- The DB holds what eBay shows; change it only after eBay accepts the update.
- Placing an AliExpress order is never retried; an unclear result becomes status `check`.
- Unknown freight is an error, never free shipping. A >50% source price drop is not followed.

## Current Build Status

### ✅ Done (tested against fakes only, not yet with live eBay/AliExpress credentials)
- Auth, eBay + AliExpress OAuth, multi-account, demo mode
- Import (bulk), AI/rule title, VeRO scan, pricing, variations, publish, CSV export
- Monitor + repricer, alerts (in-app + Telegram)
- Orders: sync, place on AliExpress, tracking to eBay; dashboard

### 📋 Todo
- eBay requests were checked against eBay's published OpenAPI files; still verify with eBay Sandbox and a real AliExpress DS app
- Deployment, migrations
- Stripe plans/limits, admin, competitor repricer, Amazon source

## Key Files to Know
- `SKILL.md` — Master spec, all skills, database schema, API reference
- `backend/api/aliexpress/client.py` — AliExpress API client
- `backend/api/ebay/client.py` — eBay API wrapper
- `backend/jobs/monitor.py` — Inventory monitor job
- `backend/services/` — Pricing, listing, order logic
- `frontend/app/(app)/` — All screens

## If You Get Stuck
1. Check SKILL.md for the relevant skill/pattern
2. Read existing similar code in the project
3. For eBay API issues: check https://developer.ebay.com/devzone/rest/api-docs
4. For Amazon scraping issues: check if HTML structure changed, update selectors
5. List what you need (credentials, decisions) clearly in Vietnamese for owner
