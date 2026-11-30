# Finishing rules — autoanime

Target branch: master
Commit message: "<Area>: <what changed, in plain words>", like `Images: covers and posters are downloaded once into /data/images as WebP`
Push feature branch: no feature branch; push local master with `git push origin master` (Thomas, 2026-11-30: branch "master")
PR: none while the work is pushed to master; for a branch, open the "Create a pull request" link GitHub prints after the push, base master (gh is not installed)
Before landing: `cd backend && uv run pytest -m "not network"`; `cd frontend && npm run lint && npm run build`
Never: force-push; push a `v*` tag (it starts the release); commit `.env`
After landing: none (you deploy)
Commit this file: yes
