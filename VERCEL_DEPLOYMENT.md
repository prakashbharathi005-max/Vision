# Vercel deployment architecture

VISION is deployed as a FastAPI Vercel Function from `app/main.py`. The dashboard, public health endpoint, authenticated API routes, static assets, and templates are supported by this deployment.

## Required production configuration

Set these variables in the Vercel project before using the dashboard with real data:

- `DATABASE_URL`: a managed PostgreSQL connection string. Vercel's filesystem is ephemeral, so SQLite is not production persistence.
- `VISION_API_TOKEN`: a long random operator token. Keep it server-side and enter it only in the dashboard's session-only token field.
- `GEMINI_API_KEY`: optional; omit it to retain safe fallback mode.
- `TELEGRAM_BOT_TOKEN` and `TELEGRAM_ALLOWED_USER_ID`: optional notification integration credentials.

Run `alembic upgrade head` against the production database from a controlled migration job before enabling normal writes. Never run migrations from every serverless invocation.

## Components that do not run in Vercel Functions

Telegram polling and APScheduler are long-lived processes. They are intentionally disabled in the Vercel runtime. Run `python -m app.scheduler.runner` on a separate persistent worker connected to the same PostgreSQL database when scheduled monitoring and Telegram delivery are required.

When no `DATABASE_URL` is supplied in Vercel, the application falls back to `/tmp/vision.db` only to keep the deployment diagnosable. That fallback is ephemeral and must not be treated as a production data store.

## CI/CD

`.github/workflows/ci.yml` runs on pull requests and pushes to `main` or deployment branches. Vercel's existing Git integration creates previews for pull requests/branches and production deployments from the configured production branch. The Vercel project currently has no environment variables configured, so production data-backed verification remains blocked until the owner supplies the database and operator-token configuration.

The CI workflow also runs `pip-audit`; dependency pins, including FastAPI and Starlette, are kept at patched versions rather than allowing known-vulnerable packages to pass the deployment gate.
