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

## Launch integration (phase 3)
- run.bat uses the existing virtual environment, reports free space before installation, checks for a release and starts through hub_launch.py.
- A cross-process OS lock protects the source directory from overlapping launches and updates. A lock file remains after closing; the OS releases its lock automatically.
- Recovery runs before importing app modules. Direct main.py execution uses the same guard.
- update.bat applies verified updates only after the user closes Chappy Hub and answers y. Startup only checks for updates; no silent source replacement.
- This bootstrap revision must be installed once manually; future source-only updates do not change the launcher, requirements or virtual environment. No release manifest is published yet.
- Tests cover cross-process exclusion, recovery before import, and approval/cancellation. Windows GUI, actual network release and power-loss durability still require verification.

## Bootstrap distribution (phase 4)
The CI packaging job builds the nine-file allowlisted patch only after all four unit-test jobs succeed. The patch is for existing v0.11.0 installs and requires the app to be closed before copying. The GUI reads the local version marker. The existing virtual environment and user state are not included in the archive. No production manifest is published at this stage.

## Startup auto-update (phase 5)
The optional launcher patch enables source-only automatic updates at application launch, under the same OS lock as the app. The existing manual update command remains. Offline launch (`run.bat --offline`) or the local marker `.hub-auto-update-disabled` skips network checks. Interrupted updates recover and skip the next automatic attempt; other update errors fall back to the installed version only if recovery succeeds. No background updater is installed. The launcher itself is outside the old update allowlist and therefore needs one final manual patch.

## GUI update checks
A QTimer checks every 10 minutes via an isolated, read-only QProcess. Manual checking offers explicit restart; run.bat receives exit code 42, releases the old process lock and starts a forced update. No replacement while the browser is running. Cache-busting query on the manifest avoids ordinary stale CDN results. The cause of the reported startup failure is not yet established; inspect startup_log.txt. v0.12.3 bootstrap is a one-time upgrade for launcher changes and new UI modules.
