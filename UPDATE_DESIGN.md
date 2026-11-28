# v0.12 update foundation
- Runtime state is stored by MainWindow in Qt AppDataLocation, outside the source folder.
- Do not replace .venv, browser profile, runtime JSON, logs or backups.
- hub_update.py check: read fixed public GitHub manifest (404 means not published).
- hub_update.py disk: report free space for app and temp volume.
- hub_update.py stage: download only differing Python sources from an immutable commit, verify SHA-256, compile and stage in memory. No installation in this phase.
- The manifest must be published only after a reviewed release commit and test results. Do not point at a moving branch for payload files.
- Next gate: transactional apply/recovery, single-instance exclusion, Windows startup integration and real-machine test. No unattended code execution or browser automation is added.
- .gitignore does not untrack existing data samples. Review them separately before any repository cleanup.

## Transaction core (phase 2)
The isolated transaction module validates staged sources, saves a bounded recovery journal before replacement, atomically replaces individual files, and commits the version last. Ordinary errors roll back; interrupted updates can be recovered using the pending journal before launch. The latest backup is retained. The caller must hold an exclusive lock; this module is not wired to the launcher yet. Power-loss durability and Windows live-app locking remain unverified.
