# Safety

Learned by dev-convention-learner. Edit freely — your edits win.

- The live AutoAnime runs on the server at 192.168.1.202: read its database only inside `BEGIN READ ONLY; … ROLLBACK;`, never write to it, and never deploy there; the user deploys — seen 1, human, 2026-11-30
