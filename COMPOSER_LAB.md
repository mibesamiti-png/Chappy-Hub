# Composer Lab — phase 1

Read-only batch report in the existing diagnostics JSON, key composer_lab.
A: existing recognition; B: editable attributes; C: visible geometry; D: form ancestry; E: currently observed focus; F: B/C/D agreement; G: exact legacy exclusion rules and ancestor depth; H: visible editable state.
Results are independent observations, not a recommended action or an automatic selector. No input text, DOM text, screenshots, cookies, or storage are collected by this new module. No click, focus change, DOM write, input, or send. Candidate list capped at 40; truncation reported. Focus can be lost when opening diagnostics. User-confirmed ground truth, separate panel/overlay and saved multi-state comparison are deferred until actual measurements are available.
Tests use synthetic DOM doubles, not the live site. No live functional input or sending tests.

## Phase 2: exclusion explanation

Observed 2026-11-28: a visible focused textbox under a MAIN ancestor at depth 51 was rejected by the sidebar class substring rule. Schema 2 adds per-candidate exclusion_audit: MAIN substring hits, other hits, semantic regions, overlap, and a descriptive classification. No existing recognition rules are changed. Tests reproduce 51 levels, nested navigation, search, dialog, hidden and disabled controls. Classification is descriptive, not ground truth or permission to interact. Actual browser state coverage remains pending.

## Phase 3: manual session comparison

Each explicit existing diagnostic action appends a compact metadata-only snapshot to `composer_lab_history`. The most recent eight successful captures are retained in memory; restarting clears them. No page URL, title, message text or input value is retained by the new history. Candidate numbers are local to each capture. Home/new versus existing is a URL-path observation, not a guarantee of new-chat state. Sidebar open/closed and attachment conditions are user-observed, not inferred. No background sampling or interaction. Production recognition remains unchanged.

## Phase 4: manual test-condition labels

The diagnostic control includes a fixed condition dropdown. A label is captured at the moment the explicit diagnostic action is invoked and retained with its session snapshot. It is user-declared, not an automatic detection of input content or attachment presence. No input value or attachment name is read by the new feature. Unknown labels are normalized to unspecified. Existing recognition and interaction paths are unchanged.

## Diagnostic research closure — 2026-11-28

13 manually supplied observations across 0.13.2–0.13.5: A selected zero in all 13; B/C/D/F/H each reported one in all 13; E reported one in 12. The final three captures explicitly label empty, typed, and attachment conditions. These are user-declared labels, not automatic verification of content or attachment presence. The prior eight captures include one home/new and one generating observation. They are not independent samples of every possible UI state. A MAIN ancestor at depth 51 and a DIV ancestor at depth 57 were directly observed with the same class substring exclusion. Some intermediate captures preserve classification but not exact ancestor identity; those fields are null in the fixture. Candidate counts are not independently confirmed ground truth or interaction success rates.

The sanitized observation fixture contains numeric geometry, aggregate counts, state labels and limited ancestry metadata only. No chat URLs, titles, user text, filenames, account data or raw DOM. Replay checks validate the history contract; separate synthetic DOM doubles test geometry variations and hidden duplicates. No production source changes, no new client release, no sending or recovery changes. Further work on interaction automation is not part of this diagnostic closure.
