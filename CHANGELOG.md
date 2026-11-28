# v0.11.0

- 会話別の手動指示キュー、進捗保存・復元、JSONの安全な置換、復元前検証。
- 旧自動送信コントローラを通常起動から外した。
- 詳細は UPDATE_v0.11.0.md。

# CHANGELOG

## v0.10.1 - 2026-09-22
- Fixed fixed-chat edit dialog failing to persist URL/name/folder/favorite changes
- Removed accidentally injected project-only chat_titles/chat_urls code from ChatDialog.value()
- Added a visible '固定チャットを更新しました' status after successful save
- Added regression checks for fixed-chat URL persistence


## v0.10.0 - 2026-09-22
- Added project-file search and file-type filters
- Added project-file right-click menu: open / parent folder / copy path / copy filename
- Added file-list summary counts
- Added project-history search and type filters
- Added history summary counts
- Added current-project quick actions: main chat / workspace / copy workspace path
- Quick actions resolve the project from the current ChatGPT URL, not list selection
- Added human-readable labels for related chats
- Current ChatGPT page title is captured when adding the current URL as a related chat
- Added related-chat context menu: open / make primary / rename / copy URL / remove
- Added related-chat count display
- Related chat display names survive project editing
- Existing v0.09 file/history/multi-chat and v0.08 recovery features are preserved


## v0.09.0 - 2026-09-22
- Added project detail tabs: Overview / Files / Related Chats / History
- Added recent project-file browser (up to 200 recent files, recursive)
- Double-click project files to open them with Windows
- Added multiple related ChatGPT URLs per project while keeping a primary chat
- Added current-URL quick add/remove for project related chats
- Project URL matching and global search now include all related chats
- Added persistent download history per project
- Added persistent automation/recovery history per project
- Double-click path-bearing history entries to open downloaded files
- Auto-workspace downloads now avoid overwriting by adding _2, _3, ...
- Added activity history / download-folder / chat-folder data to backups


## v0.08.0 - 2026-09-22
- Added ChatGPT generation-error detection (timeout/network/generation failure)
- Added safe automatic retry/regenerate using Windows native input
- Added configurable retry limit and retry delay
- Added no-activity watchdog for stalled generations
- Recovery retries do not consume the configured continuation count
- Final continuation now waits for the final assistant response to finish before automation completes
- Added current-project and workspace banner resolved from the open ChatGPT URL
- Current matching project is auto-selected when visible in the project list
- Recovery settings are saved per project and in global fallback settings


## v0.07.1 - 2026-09-22
- Project dialog can choose a workspace folder or related file with buttons
- Project add/edit dialog can copy the currently open ChatGPT URL
- Downloads automatically use the workspace associated with the current ChatGPT URL
- If no workspace is configured, the first chosen download folder is remembered
- First chosen folder is also saved back to the matching project
- Download progress/status is shown in the Projects tab
- Project list context menu now supports open/edit/delete
- Fixed-chat folders can be created explicitly
- Fixed chats can be dragged between folders and the category is persisted


## v0.07.0 - 2026-09-22
- Project-centric UI: automatic continuation moved into the Project tab
- Double-click a project to open its related ChatGPT conversation
- Automation mode is now exclusive: repeat one instruction OR send a sequence
- Repeat count / stable wait / cooldown / timeout moved under collapsible Detailed Settings
- Automation settings are stored per project
- Project creation pre-fills the currently open ChatGPT URL
- Fixed chats are grouped into folder-like categories
- Right-click a fixed chat to convert it into a project while keeping the URL
- Favorite checkboxes added directly to fixed-chat and project lists
- Qt WebEngine downloadRequested is now handled with a normal Save As dialog
- Existing v0.06.14 response-fingerprint completion detection and Windows SendInput sending are preserved


## v0.06.14 - 2026-09-22
- Reworked response completion detection using assistant message fingerprints
- Track assistant message count / length / fingerprint without reading answer body into Python
- Require a newly-started response after each automated send before considering completion
- Reset stability timer whenever the assistant response changes
- Strict send-button whitelist; removed generic button/type=submit fallback
- Do not look for send button before text is entered
- Re-detect send button and coordinates after paste to avoid stale-position misclicks
- Native Windows Enter is now the primary send action
- Strict freshly-detected send-button click is fallback only
- Refuse to click if the send button cannot be identified with high confidence


## v0.06.13 - 2026-09-22
- Return all ChatGPT JavaScript results with JSON.stringify()
- Decode JavaScript results explicitly with json.loads()
- Avoid QWebEngine JavaScript-object to QVariant conversion issues
- Improved empty/invalid JavaScript result diagnostics
- Added build-time Node.js syntax checks for every runtime JS block
- Preserved Windows SendInput automation


## v0.06.12 - 2026-09-22
- Fixed Windows SendInput startup crash
- Moved ctypes WinAPI structures to module scope
- Replaced nested ULONG_PTR reference with ctypes.c_size_t
- Fixed INPUT / MOUSEINPUT / KEYBDINPUT cross-references
- Clamp absolute virtual-desktop mouse coordinates


## v0.06.11 - 2026-09-22
- Added Windows SendInput based browser automation
- DOM is used only to locate the real ChatGPT composer and send button
- Real OS mouse click focuses the composer
- Real OS Ctrl+A / Backspace / Ctrl+V enters prompt text
- Real OS mouse click presses the send button
- Supports virtual desktop coordinates for multi-monitor setups
- Verifies that ChatGPT actually started sending before success


## v0.06.10 - 2026-09-22
- Fix Qt WebEngine fatal startup crash caused by missing resource path
- Dynamically locate qtwebengine_resources*.pak
- Dynamically locate qtwebengine_locales
- Dynamically locate QtWebEngineProcess.exe
- Configure WebEngine paths before importing QtWebEngine
- Added webengine_probe.py startup diagnostics


## v0.06.9 - 2026-09-22
- Keep real keyboard input from v0.06.8
- Replaced unreliable QTest mouse click fallback
- After real input, try DOM HTMLElement.click()
- Then pointerdown/mousedown/pointerup/mouseup/click event sequence
- Then form.requestSubmit()
- Final fallback: focus send button in DOM and send Qt Space key
- Verify message send after every fallback stage


## v0.06.8 - 2026-09-22
- Send text using real Qt keyboard paste events
- Send using a real Enter key event first
- Fallback to a real Qt mouse click on the detected send button
- Keep strict Composer detection from v0.06.7
- Hide People / Memo / Preset tabs
- Remove People / Memo from search and Home dashboard
- Existing hidden data is preserved, not deleted


## v0.06.7 - 2026-09-22
- Replaced broad first-match editor detection with scored Composer detection
- Strongly prefer bottom-of-window ChatGPT prompt composer
- Exclude sidebar/dialog/search editors
- Scope send-button detection to the selected Composer only
- Reject low-confidence editor/button matches instead of typing into the wrong area
- Highlight detected editor in red and send button in green during diagnostics


## v0.06.6 - 2026-09-22
- Reworked ChatGPT composer input for ProseMirror/contenteditable
- Expanded composer/send-button selectors
- Wait/retry while the Send button becomes enabled
- Added form.requestSubmit fallback
- Verify that a message was actually sent before counting it as success
- Expanded diagnostics for composer/form/send button


## v0.06.5 - 2026-09-22
- Detect and repair broken pip inside .venv
- Use ensurepip to self-heal pip
- Automatically rebuild .venv if pip repair fails
- Removed unnecessary automatic pip upgrade
- Added reset_python_environment.bat


## v0.06.4 - 2026-09-22
- Fixed startup crash: missing MainWindow._capture_current_chat
- Added static check for MainWindow signal targets
- Set Qt default locale to Japanese before QtWebEngine import
- Explicitly locate PySide6 qtwebengine_locales directory


## v0.06.3 - 2026-09-22
- Japanese-first embedded browser language
- Japanese UI terminology
- Register currently-open ChatGPT chat automatically
- Added Help tab
- Added explanatory tooltips
- Localized project status labels while preserving data compatibility


## v0.06.1 - 2026-09-22
- Fixed first-run startup failure when PySide6 is not installed
- run.bat now creates a local .venv automatically
- run.bat automatically installs requirements when needed
- install.bat now uses the same local .venv


## v0.06 - 2026-09-22
### Added
- Home Dashboard
- Startup Home view
- Active Projects summary
- Next Actions summary
- Recent Memo summary
- Recent People events summary
- Dashboard quick navigation
- Project progress 0-100%
- Project-specific Prompt Sequence
- Load Project Sequence into Auto tab
- Project progress / sequence search integration

### Changed
- ProjectManager backward-compatible migration for progress and sequence
- Project list now shows progress
- Project detail now shows sequence

## v0.05 - 2026-09-22
- People event history
- Project status / next action
- Backup / Restore
- Auto backup

## v0.04 - 2026-09-22
- Global Search
- People
- Tags / Favorites

## v0.03 - 2026-09-22
- Fixed Chats
- Projects
- Memo

## v0.02 - 2026-09-22
- Auto Continue improvements
- Prompt Sequence
- Diagnostics

## v0.01 - 2026-09-22
- Initial implementation
