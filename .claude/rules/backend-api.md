---
paths:
  - "backend/app/api/**"
  - "backend/app/main.py"
---

# Backend API conventions

Learned by dev-convention-learner. Edit freely — your edits win.

## Sign-in
- Every router is added in `create_app` with `dependencies=[Depends(auth_api.guard)]`, and every route is admin-only unless its `(method, path)` is in `USER_ROUTES` in `backend/app/api/auth.py` (the Schedule, TMDB search, images, events, requests); a live event a user's screen needs goes in `USER_EVENTS` in `backend/app/api/system.py`, which a user gets with no payload, like `/api/requests` and `request.updated` — seen 1, human, 2026-12-13
