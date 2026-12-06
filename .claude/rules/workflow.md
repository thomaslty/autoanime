# Workflow

Learned by dev-convention-learner. Edit freely — your edits win.

- On this Ubuntu machine the backend tests use the compose Postgres, since `autoanime-dev-postgres` on 127.0.0.1:55432 is not there: `TEST_ADMIN_DATABASE_URL=postgresql://autoanime:autoanime@<autoanime-postgres IP>:5432/autoanime uv run pytest` (the IP from `docker inspect autoanime-postgres`) — seen 1, code, 2026-12-06
- Playwright specs here run on the cached `~/.cache/ms-playwright/chromium_headless_shell-1255` through a temporary config that sets `launchOptions.executablePath`, deleted after the run: `npx playwright install` refuses Ubuntu 26.04 for the project's Playwright — seen 1, code, 2026-12-06
- A worktree's own stack runs beside the main checkout's through an uncommitted `docker-compose.worktree.yml` with other `container_name`s, `ports: !override` (like `3100:3000`) and `START_ENGINE=false` / `START_WORKER=false`, started with `-p <name>`; its database is the local one copied with `pg_dump -Fc` from `autoanime-postgres` into its own Postgres before the app starts — seen 1, code, 2026-12-06
- A worktree runs its own stack from an uncommitted `docker-compose.worktree.yml` (its own container names, app port and Postgres under its `./data/postgres`); check `docker ps` for the ports other worktrees hold first, like 3100 (untracked-seasons) and 3200 (burnin) beside this one's 3300 — seen 3, code, 2026-12-06
