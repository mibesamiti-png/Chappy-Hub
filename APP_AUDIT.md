# App-wide audit — phase 1

Scope: current main at 777c7d5, plus separate pending project repair PR #7. Audit-only branch; no production code changes.

## Initial source-confirmed findings
- A01: ProjectDialog.value references undefined chat_titles. Both create paths and edit fail when saving. Fix and Qt tests in PR #7.
- A02: ControlPanel defines _build_help_tab three times, refresh_dashboard twice, and _open_dashboard_project twice. Earlier definitions are shadowed by Python; user-visible impact and differences must be checked before removal.
- A03: ChatManager.all and ProjectManager.all catch read/parse errors and return []; add then writes this list, potentially replacing damaged original JSON. Treat as data-integrity defect; use strict mutation reads and temporary fixtures, never actual user files. Check other managers for the same pattern.
- A04: BackupManager.import_zip prevalidates JSON but writes individual files sequentially without transaction rollback if a later write fails. Test simulated failure; no evidence of an actual user incident.
- A05: Previous CI focuses on updater; existing smoke, manual queue and signal tests were not included in that workflow. Audit adds independent diagnostics, and PR #7 adds real Qt dialog tests.

## Next
Read audit results (continue-on-error diagnostic steps are not proof of passing). Expand coverage for filtered lists, project/chat association, backup and restore, downloads, updater paths, and safe startup. Prioritize reproducible failures, data loss risks, and compatibility. Avoid broad refactors, actual user data, or browser sending automation. Separate audit and product patches.
