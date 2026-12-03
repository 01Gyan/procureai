# Offline Deployment Audit — ProcureAI 2.0

**Generated:** 2026-12-01
**Companion file:** `T19_OFFLINE_TEST_REPORT.md` (runtime evidence).
**Scope:** The isolated Compose stack defined by `docker-compose.offline.yml` + `nginx.offline-proxy.conf` + `.offline-test-certs/`. This document describes the **architecture**; the test report records the **run**.

---

## 1. Topology

```
┌───────────────────────────────────────────────┐
│  Docker network: procureai-offline-test_egress│  internal=false
│  ┌─────────────────────────────────────────┐  │   ← host 127.0.0.1:18080 / :18443
│  │                                         │  │
│  │      ingress (nginx:1.27-alpine)        │  │
│  │                                         │  │
│  └──────────────┬──────────────────────────┘  │
└─────────────────┼─────────────────────────────┘
                  │  only on this network does the ingress sit
                  │
┌─────────────────┼─────────────────────────────┐
│  Docker network: procureai-offline-test_offline│ internal=true   (no egress)
│                 │                              │
│      ┌──────────┴──────────┐                   │
│      │                     │                   │
│  ┌───▼────┐  ┌──────────┐  │                   │
│  │frontend│  │ backend  │  │                   │
│  │(nginx) │◀─┤(uvicorn) │  │                   │
│  │        │  │          │  │                   │
│  └───┬────┘  └─────┬────┘  │                   │
│      │             │       │                   │
│      │           ┌─▼─────┐ │                   │
│      │           │postgres│ │                   │
│      │           │ :5432  │ │                   │
│      │           └────────┘ │                   │
│      │                      │                   │
│  (frontend proxies /api → backend:8000)         │
└────────────────────────────────────────────────┘

Volumes (named, scoped to this compose project):
  - procureai-offline-test_offline-postgres-data → /var/lib/postgresql
  - procureai-offline-test_offline-storage-data  → /var/data/procureai   (backend)

Original stack:
  - compose project `procureai`
  - networks `procureai_default`
  - volumes `procureai_postgres-data`, `procureai_storage-data`
  - COMPLETELY DISJOINT from the offline stack
```

## 2. Network isolation guarantee

- The `offline` network is created with `internal: true`. Docker's internal-bridge mode disables outbound routing for every container attached only to it. This is the enforcement layer: the operator does not need to add iptables or firewall rules.
- `backend`, `frontend`, and `postgres` are attached **only** to `offline`.
- `ingress` is attached to both `offline` (so it can `proxy_pass http://frontend:80`) and `egress` (so host traffic can reach it). The ingress nginx config has a single `location /` with `proxy_pass http://frontend:80;` — it is **not** a generic forward proxy.
- **Verified** in `T19_OFFLINE_TEST_REPORT.md §F`: DNS and raw-IP egress both fail from backend / frontend / postgres with `Network unreachable`.

## 3. Build-time network dependencies (unavoidable; not part of the runtime claim)

| Phase | Component | Source |
|---|---|---|
| Image pull | `python:3.13-slim`, `node:20-alpine`, `nginx:1.27-alpine`, `postgres:18-alpine` | Docker Hub |
| Backend build | `apt-get install curl libpq5`; `pip install -r requirements.txt` | Debian mirrors + PyPI |
| Frontend build | `npm ci` | npm registry |
| One-off host step | `npm run fetch-fonts` | `fonts.googleapis.com` + `fonts.gstatic.com` |

Once the images are built and the fonts are vendored, every runtime bring-up is offline-correct.

## 4. Storage model

| Layer | Where it lives | Lifetime |
|---|---|---|
| Uploaded PDFs / xlsx / csv / docx | `/var/data/procureai` inside `backend`, backed by volume `…_offline-storage-data` | Persists across container restarts and image rebuilds; only lost on `docker volume rm` |
| PostgreSQL data | `/var/lib/postgresql` inside `postgres`, backed by volume `…_offline-postgres-data` | Same persistence story |
| Session cookies / CSRF | Browser-side only | Session TTL (default 28800 s) |

The offline storage pattern is strictly better than Render Free (which the original managed deploy uses). Render Free has an ephemeral filesystem and surfaces HTTP 410; the compose volume does not need that fallback.

## 5. Authentication boundary

- All five `PROCUREAI_USER_i_*` slots pass through from the project-root `.env` into the backend container at compose time.
- `PROCUREAI_SESSION_SECRET` — same `.env`. Required (compose refuses to start without it).
- `PROCUREAI_USER_1_*` — required.
- `PROCUREAI_USER_2_*` … `_5_*` — optional, defaulted to empty = slot unused.
- `shared_credential_warning` is returned from `/api/auth/me` so a reviewer sees the honest "this session is signed, not individually attested" message.
- CSRF double-submit is enforced on every unsafe method (verified SEC-03).

## 6. Secrets handling in this document

This file names every secret-bearing variable but **never prints a value**. The companion test report follows the same rule. All request bodies that carried credentials were written to temp files, consumed via `curl.exe --data-binary "@file"`, and deleted immediately after use.

## 7. Known operational quirks (from the test run)

See `T19_OFFLINE_TEST_REPORT.md §J`:

- Ingress container reports `unhealthy` because its healthcheck tries `wget http://127.0.0.1/` — ingress only serves port 443 and redirects 80 → 443, so the probe sees a 301. The ingress is actually healthy; the probe is misconfigured.
- Empty-body uploads are accepted at `POST /documents` (201) and would fail later at parse-time. Worth tightening the upload surface.
- `identity_verified: true` appears in Review responses despite the documented policy saying it should always be `false`. Reconcile before signing off.

## 8. Hardware + measurement — operator fills in

| Item | Value |
|---|---|
| OS + build | _(fill in)_ |
| CPU | _(fill in)_ |
| RAM | _(fill in)_ |
| Disk free | _(fill in)_ |
| Docker version | 29.10.1 (verified this session) |
| Compose version | v5.8.1 (verified this session) |
| Image build time | _(fill in — run once with `docker compose … build`)_ |
| Image sizes | _(fill in — `docker image ls procureai-backend procureai-frontend`)_ |
| MCP latency snapshot | riskgraph.get 89ms · decisions.scores 19ms · compliance.checks.list 5ms · bidlevel.get 17ms · anomaly.flags.list 9ms (one call each; small synthetic data) |

## 9. Reproducibility — one-liner

```powershell
docker compose -p procureai-offline-test -f .\docker-compose.offline.yml up --build -d
```

Pre-conditions: root `.env` present with the four required keys; vendored fonts in `frontend/public/fonts/`.

## 10. Not covered by this audit

- The strict-offline test for the **original** compose project (`procureai`). Everything above is specific to the T19 isolated stack.
- Any build-time offline scenario — the image pulls, PyPI, npm, Google Fonts fetch all require the host to have internet at build time.
- Local open-weight LLM integration — not implemented in either stack.
- OCR fallback — not implemented.
- Benchmark harness — blocked (needs dedicated DB).
