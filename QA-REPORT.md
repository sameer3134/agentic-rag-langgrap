# QA Report: Docker stack + browser

Date: 2026-12-20 · Branch: `feat/fastapi-nextjs-ui` · Stack: `docker compose up` (phoenix, backend, frontend) · Browser: Playwright (Chromium) against http://localhost:3000

## Verdict

**Conditional pass.** Infrastructure, BFF, security posture, validation and error handling all behave correctly. The **happy-path RAG flow (embed, retrieve, grade, generate) could not be verified**: the supplied OpenAI key authenticates but the account has **no credits** (`429 insufficient_quota`). Re-run sections 3 and 4 after topping up.

Two real defects were found and fixed during QA (section 5). They are uncommitted.

## 1. Build and runtime

| Check | Result |
|---|---|
| `docker compose config` valid | Pass |
| Backend and frontend images build | Pass |
| All 3 containers start; backend + frontend report `healthy` | Pass |
| Backend and frontend run as non-root (uid 10001) | Pass |
| Backend port 8000 **not** reachable from host | Pass |
| Phoenix bound to 127.0.0.1:6006 only | Pass |
| Phoenix has a healthcheck | Not defined (gap) |

## 2. Security and BFF

| Check | Result |
|---|---|
| CSP, X-Frame-Options, nosniff, Referrer-Policy, Permissions-Policy, HSTS present | Pass |
| `connect-src 'self'`; browser only calls same-origin `/api/*` | Pass |
| Backend rejects wrong/missing `X-API-Key` (401) from inside the network | Pass |
| `/healthz` public, `/api/*` protected | Pass |
| BFF `/api/health` returns status + Phoenix URL | Pass |
| Request id is identical in browser error, BFF log and backend log | Pass |
| No raw exception text in query errors (generic message + ref id) | Pass |

## 3. Browser UI

| Check | Result |
|---|---|
| Name gate rejects `!!!` with inline message | Pass |
| Valid name opens workspace; persists across reload (localStorage `crag.user`) | Pass |
| Switch user returns to the name gate | Pass |
| Phoenix link points to http://localhost:6006; Phoenix UI loads | Pass |
| Non-PDF upload rejected per file (`notes.txt: not a PDF`) | Pass |
| Valid PDF reaches ingest, shows "Ingesting…", then result list | Pass (ingest itself blocked by quota) |
| Query failure shows alert with reference id; button re-enables | Pass |
| Dropzone is keyboard focusable (`role=button`, `tabindex=0`, aria-label) | Pass (DOM-verified; Enter-to-open not exercised) |
| Console errors | 1: `/favicon.ico` 404 (cosmetic) |

## 4. Not verified (blocked by OpenAI quota)

- Successful ingest, dedup (SHA256) on re-upload, per-user isolation with real data
- Query answer, citations, debug panel, reformulation loop, `not_found` refusal
- Ragas eval (`eval.py`, unverified before this QA as well)

## 5. Defects found

| # | Severity | Finding | Status |
|---|---|---|---|
| 1 | High (observability) | Backend trace export to Phoenix returned **401 "Invalid token"** every ~15 s: current `arizephoenix/phoenix:latest` enables auth by default, so tracing silently never worked in Docker. | **Fixed**: `PHOENIX_ENABLE_AUTH: "false"` in `docker-compose.yml`. After the fix: 0 export errors; project `crag-pipeline` appears in Phoenix. |
| 2 | Medium (security) | Ingest `failed` list returned the raw upstream exception to the browser, including a fragment of the OpenAI key (`sk-place****…`). This violates the "no exception text in responses" rule. | **Fixed** in `backend/ingest.py`: only our own `ValueError` reasons are shown; others show the exception type (e.g. `RateLimitError`). Full text still logged. Regression test added (backend: 117 passed, 100% coverage). |
| 3 | Low | `/favicon.ico` returns 404. | Open |
| 4 | Low | Phoenix image tag is `latest` (this is what caused #1). Pin a version. | Open |
| 5 | Low | Phoenix service has no healthcheck; `depends_on` doesn't wait for readiness. | Open |
| 6 | Info | Phoenix auth is off. Acceptable because the UI is bound to localhost and the collector is only on the compose network; re-evaluate for any public deployment. | Note |

## 6. Housekeeping

- The root `.env` (git-ignored) holds the real OpenAI key you supplied. It was not committed or logged. **Consider rotating that key**: it was pasted into chat.
- Uncommitted changes: `backend/ingest.py`, `backend/tests/test_ingest.py`, `docker-compose.yml`, this report.
