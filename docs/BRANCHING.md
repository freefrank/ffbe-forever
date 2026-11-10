# Branching and workflow

Two branches, one direction of flow:

    exvius-live  (plain game: every bug / QoL fix, NO customization)
         |  git merge exvius-live
         v
    main         (= exvius-live + the FFBE-Forever customization layer)

- **Shared fix** (bug, QoL, anything Exvius Live also needs): commit on `exvius-live`,
  then `git switch main && git merge exvius-live`.
- **Forever-only change** (dashboard, config, banner progression, Forever build target):
  commit directly on `main`. Never merge `main` into `exvius-live`.
- Forever-only code lives in its own files where possible (`exvius_config.py`,
  `settings_ui.py`); edits inside shared files stay as small one-line hooks to keep merges clean.
- `git diff --stat exvius-live main` always shows exactly what is Forever-specific.
- `exvius-live` is local; publish its server files to the exvius-live-feed repo as OTA patches.
