# Changelog

## [0.1.1](https://github.com/moinferdi/minomi/compare/v0.1.0...v0.1.1) (2026-12-29)


### Bug Fixes

* **deps:** sync root package-lock.json ([#2](https://github.com/moinferdi/minomi/issues/2)) ([ef76a9b](https://github.com/moinferdi/minomi/commit/ef76a9b80bb95f9bd70a5f2e6efd0cc47730bd88))

All notable changes to minomi are documented in this file. The format follows
[Conventional Commits](https://www.conventionalcommits.org/) and releases are
generated automatically by `semantic-release` from commits on `main`.

## v0.1.0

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
