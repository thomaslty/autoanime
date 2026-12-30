# Safety

Learned by dev-convention-learner. Edit freely — your edits win.

- The live AutoAnime runs on the server at 192.168.1.202: read its database only inside `BEGIN READ ONLY; … ROLLBACK;`, never write to it, and never deploy there; the user deploys. Its Jellyfin's logs and sonarr-anime's API may be read for an investigation, GET only — seen 2, human, 2026-12-30
