# Changelog

## [0.3.1](https://github.com/moinferdi/minomi/compare/v0.3.0...v0.3.1) (2027-01-01)


### Bug Fixes

* findings in security review ([#6](https://github.com/moinferdi/minomi/issues/6)) ([a42ae74](https://github.com/moinferdi/minomi/commit/a42ae74e6d9e6d67cf09e0dcef0d0a64ed3ad708))

# [0.3.0](https://github.com/moinferdi/minomi/compare/v0.2.0...v0.3.0) (2027-01-01)


### Features

* **backend:** add pages and elements through backend ([#5](https://github.com/moinferdi/minomi/issues/5)) ([e8d54af](https://github.com/moinferdi/minomi/commit/e8d54af114aa7efee6e401fddcd00c3f64c73de7))

# [0.2.0](https://github.com/moinferdi/minomi/compare/v0.1.1...v0.2.0) (2026-12-29)


### Features

* **backend:** add blocks and layouts creation to backend ([#4](https://github.com/moinferdi/minomi/issues/4)) ([e1e94e5](https://github.com/moinferdi/minomi/commit/e1e94e57f444aeebb6a21d9380d87ef59bc722b9))

## [0.1.1](https://github.com/moinferdi/minomi/compare/v0.1.0...v0.1.1) (2026-12-29)


### Bug Fixes

* **deps:** sync root package-lock.json ([#2](https://github.com/moinferdi/minomi/issues/2)) ([ef76a9b](https://github.com/moinferdi/minomi/commit/ef76a9b80bb95f9bd70a5f2e6efd0cc47730bd88))

## 0.1.0 (2026-12-29)

Initial baseline: Phase 0 scaffolding and Phase 1 (media, collections,
entries).

### Features

- Backend: FastAPI application skeleton, PostgreSQL 17 with Alembic, JWT/bcrypt
  auth, rate-limited login, admin user management, media uploads with
  magic-byte checks and delete guard, collections with validated field
  definitions and safe schema evolution, collection entries with dynamic
  validation, search, sort and delete guards.
- CMS: Vue 3 + shadcn-vue/Tailwind v4 admin SPA with login, auth store, HTTP
  layer, route guards, dashboard, user management and media library.
- Docker Compose setup (PostgreSQL, backend, CMS) with dev overrides, health
  checks and persistent volumes.
- Test suites: backend pytest against PostgreSQL, CMS Vitest with coverage
  thresholds.
