# minomi – Headless CMS

Self-contained, generic headless CMS: **FastAPI** (Python 3.12) + **PostgreSQL
17** + **Vue 3** with **shadcn-vue / Tailwind CSS v4**, deployed with **Docker
Compose**.

- `backend/` – FastAPI API, SQLAlchemy models, Alembic migrations, pytest
- `cms/` – Vue 3 admin SPA (Vite, shadcn-vue, Tailwind v4, Vitest)

## Quick start (Docker)

```bash
cp .env.example .env
# Generate three random values and put them into .env:
#   docker run --rm python:3.12-slim python -c "import secrets; print(secrets.token_hex(32))"
#   APP_SECRET_KEY=...   APP_ADMIN_PASSWORD=...   POSTGRES_PASSWORD=...
docker compose up -d --build
curl http://localhost:8000/healthz
```

`POSTGRES_PASSWORD`, `APP_SECRET_KEY` (at least 32 characters) and
`APP_ADMIN_PASSWORD` are required; the backend refuses to start with the old
placeholder secret and does not create the initial admin with the old default
password. Set these values **before the first start** – they are only applied
when the database/volume is created (`docker compose down -v` resets
everything, including all data).

| Service | URL |
|---|---|
| CMS (admin SPA) | http://localhost:8090 |
| API / Swagger UI | http://localhost:8000/docs |
| API base | http://localhost:8000/api/v1 |

Initial admin (from `.env`): `APP_ADMIN_EMAIL` / `APP_ADMIN_PASSWORD`.

## Development

```bash
# 1. Backend + DB with hot reload (ports: DB 5432, API 8000)
docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d db backend

# 2. CMS dev server with Vite (port 5173, proxies /api and /media)
cd cms && npm install && npm run dev
```

## Tests

Backend tests need a PostgreSQL database (default:
`postgresql+psycopg://minomi:minomi@localhost:5437/minomi_test`, override with
`TEST_DATABASE_URL`):

```bash
# e.g. start a throwaway test database
docker run -d --name minomi-test-pg -e POSTGRES_USER=minomi \
  -e POSTGRES_PASSWORD=minomi -e POSTGRES_DB=minomi_test \
  -p 127.0.0.1:5437:5432 postgres:17-alpine

cd backend
.venv/bin/pytest --cov=app --cov-report=term-missing

cd ../cms
npm run test:coverage
npm run build
```

## Current status (Phase 0 – Phase 3: media, collections, entries, blocks, layouts, pages)

Implemented:

- Repo scaffolding, `.env.example`, Docker Compose (prod + dev), backend and
  CMS Dockerfiles, nginx config
- Backend base: settings, PostgreSQL engine, Alembic (initial migration
  `0001_initial_tables` for all tables), JWT/bcrypt auth, rate-limited login,
  user management (admin only), initial data (admin + default layout
  `standard`), media static serving, `/healthz`
- CMS base: shadcn-vue + Tailwind v4 design system ("Werkstatt für Inhalte"),
  collapsible sidebar + topbar, login, auth store, HTTP layer, route guards,
  dashboard, user management (admin), placeholder views for pages,
  collections, components, layouts and media
- Phase 1 (backend): media upload/list/search/patch/delete with magic-byte
  check, size limit and reference guard; collections CRUD with validated field
  definitions (11 field types), safe schema evolution (409 instead of data
  loss) and slug generation; collection entries CRUD with dynamic Pydantic
  validation, defaults, richtext sanitizing, status/published_at, search
  (LIKE-escaped), sort and delete guards (including component instances and
  relation fields)
- Phase 1 (CMS): media view (upload button + drag & drop, search, alt-text
  dialog, copy URL, delete with 409 handling, error/retry state)
- Phase 2 (backend): blocks (components) CRUD with validated field definitions,
  safe schema evolution against page element instances, usage count and delete
  guard (page elements + layout whitelists); layouts CRUD with slot validation
  (kinds, component whitelists, max elements), safe slot change rules (409
  listing affected pages/elements) and delete guard (pages using the layout)
- Phase 3 (backend): pages CRUD with slug normalization/uniqueness, SEO fields,
  status/published_at, layout switch validation (409 listing conflicts) and
  publish validation (422 for invalid elements/unpublished collection items);
  page elements CRUD/reorder for all five kinds with slot constraints (allowed
  kinds, component whitelists, per-page max elements), gapless positions,
  sanitized rich text, reference guards for collection filters/sorts and
  preview tokens (15 min JWT)
- Tests: backend 328 tests at 100 % line coverage (`pytest --cov=app`);
  frontend 95 tests, coverage 97.7 % statements / 95.2 % branches /
  97.0 % functions / 98.6 % lines (`npm run test:coverage`)

Next: delivery API and sample data (backend), then the CMS views.

# Security fixes (2026-12-30 review)

The 2026-12-30 security review findings were fixed on branch
`fix/security-review` (see `backend/tests/test_security_review_fixes.py`):

1. Placeholder secret/default passwords: startup aborts with the old
   `APP_SECRET_KEY` or a key < 32 chars; `initial_data` aborts when the first
   admin would be created with the old default password; Compose requires
   `POSTGRES_PASSWORD`, `APP_SECRET_KEY`, `APP_ADMIN_PASSWORD` (`.env.example`
   leaves them empty with instructions).
2. Dev compose ports bound to `127.0.0.1`.
3. Login rate limit: only the right-most `X-Forwarded-For` entry is used; CMS
   nginx resolves the real IP (`set_real_ip_from`/`real_ip_header`) and
   overwrites the header with `$remote_addr`.
4. Targeted revocation: `users.token_version` (+ migration
   `0002_user_token_version`), JWT claim `ver`, `POST /auth/logout`, password
   change bumps the version; CMS logout calls the endpoint.
5. Uploads: Pillow decode + re-encode strips EXIF/GPS/comments/thumbnails,
   applies orientation, rejects corrupt/animated/oversized images.
6. `/docs` and `/redoc`: self-hosted Swagger UI/ReDoc under `/docs-assets/`
   with restrictive CSP (no CDN).
7. Timing-safe login (bcrypt also for unknown e-mails), global request body
   limit (`max_body_size`, 413), `client_max_body_size 6m` in nginx.

## Branching & releases

- `main` is the protected release branch; work happens on short-lived
  branches (`feat/...`, `fix/...`, `chore/...`, `docs/...`) merged via PR.
- PR titles and commits follow
  [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`,
  `fix:`, `chore:`, ...; breaking changes with `!` or a `BREAKING CHANGE:`
  footer). Squash-merge uses the PR title/body as commit message.
- Every push to `main` runs `semantic-release`
  (`.github/workflows/release.yml`): it bumps the version in
  `backend/pyproject.toml`, `backend/app/__init__.py`, `cms/package.json`,
  `cms/package-lock.json` and the root tooling, updates `CHANGELOG.md`,
  commits `chore(release): <version> [skip ci]`, creates the `v<version>` tag
  and a GitHub Release.
- The release job pushes with a write deploy key (`RELEASE_DEPLOY_KEY`); the
  key is the only bypass actor of the `main` and release-tag rulesets.
- Locally: `npm install` enables the commitlint hook; `npm run release:dry`
  previews the next release without publishing.

