# CHAPPY_HUB_TARGET: app/browser/chatgpt_adapter.py
# CHAPPY_HUB_RESTART: true
# CHAPPY_RETRY_DIAGNOSTICS: expose Retry button identity/context and generation-error details in diagnostics
# CHAPPY_HANDOFF_LATEST_TURN: resolve CHAPPY_NEXT from rendered latest virtualized assistant turn before history
# CHAPPY_FOREGROUND_GUARD: native input only runs when current Hub window is verified foreground
# CHAPPY_DIAG_HANDOFF_PROBE: focused diagnostics show latest/history CHAPPY_NEXT extraction status
# CHAPPY_TEXT_ONLY_COMPLETION: answer stability ignores analysis/reasoning DOM structure changes
# CHAPPY_FOCUSED_DIAGNOSTICS: completion + latest-turn + up-to-6 Python attachment visibility
# CHAPPY_HANDOFF_HISTORY_FALLBACK: latest complete marker, otherwise newest historical marker
# CHAPPY_POST_PASTE_SEND_WAIT: re-query strict send button after paste before fallback click
# CHAPPY_FULL_LOOP_DOM_FIX: virtualized messages for monitor, recovery and CHAPPY_NEXT
# CHAPPY_VIRTUALIZED_MESSAGE_FIX: group/user-message + virtualized label parsing
# CHAPPY_DOM_SURVEY: compact inspect probe + detailed diagnose survey
# CHAPPY_MESSAGE_SELECTOR_FIX: deep role lookup + conversation-turn fallback
import ctypes
import json
import sys
from ctypes import wintypes

from app.browser.composer_lab import COMPOSER_LAB_JS

from PySide6.QtCore import QTimer, QPoint
from PySide6.QtWidgets import QApplication
from PySide6.QtWebEngineWidgets import QWebEngineView


_ULONG_PTR = ctypes.c_size_t


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", _ULONG_PTR),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", _ULONG_PTR),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUTUNION(ctypes.Union):
    _fields_ = [
        ("mi", _MOUSEINPUT),
        ("ki", _KEYBDINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [
        ("type", wintypes.DWORD),
        ("u", _INPUTUNION),
    ]


class _WindowsNativeInput:
    """Windows SendInput wrapper. No external dependency required."""

    INPUT_MOUSE = 0
    INPUT_KEYBOARD = 1

    MOUSEEVENTF_MOVE = 0x0001
    MOUSEEVENTF_LEFTDOWN = 0x0002
    MOUSEEVENTF_LEFTUP = 0x0004
    MOUSEEVENTF_ABSOLUTE = 0x8000
    MOUSEEVENTF_VIRTUALDESK = 0x4000

    KEYEVENTF_KEYUP = 0x0002

    VK_CONTROL = 0x11
    VK_A = 0x41
    VK_V = 0x56
    VK_BACK = 0x08
    VK_RETURN = 0x0D
    VK_SPACE = 0x20

    SM_XVIRTUALSCREEN = 76
    SM_YVIRTUALSCREEN = 77
    SM_CXVIRTUALSCREEN = 78
    SM_CYVIRTUALSCREEN = 79

    def __init__(self):
        if not sys.platform.startswith("win"):
            raise RuntimeError(
                "Windows native input is only available on Windows."
            )

        self.user32 = ctypes.windll.user32

        self.user32.SendInput.argtypes = (
            wintypes.UINT,
            ctypes.POINTER(_INPUT),
            ctypes.c_int,
        )
        self.user32.SendInput.restype = wintypes.UINT

    def foreground_window(self, hwnd):
        """
        Bring the CURRENT Chappy Hub window to the foreground and verify it.

        Returning False is safer than sending native mouse/keyboard input to
        another visible window when an old/new Hub instance overlaps briefly.
        """
        try:
            if self.user32.IsIconic(hwnd):
                self.user32.ShowWindow(hwnd, 9)

            current = self.user32.GetForegroundWindow()

            if int(current or 0) != int(hwnd):
                try:
                    self.user32.BringWindowToTop(hwnd)
                except Exception:
                    pass

                self.user32.SetForegroundWindow(hwnd)

            current = self.user32.GetForegroundWindow()
            return int(current or 0) == int(hwnd)

        except Exception:
            return False

    def _send(self, inputs):
        if not inputs:
            return False

        arr = (_INPUT * len(inputs))(*inputs)
        sent = self.user32.SendInput(
            len(inputs),
            arr,
            ctypes.sizeof(_INPUT),
        )
        return sent == len(inputs)

    def _key_input(self, vk, keyup=False):
        flags = (
            self.KEYEVENTF_KEYUP
            if keyup
            else 0
        )

        return _INPUT(
            type=self.INPUT_KEYBOARD,
            ki=_KEYBDINPUT(
                wVk=vk,
                wScan=0,
                dwFlags=flags,
                time=0,
                dwExtraInfo=0,
            ),
        )

    def press_key(self, vk):
        return self._send([
            self._key_input(vk, False),
            self._key_input(vk, True),
        ])

    def hotkey(self, modifier_vk, key_vk):
        return self._send([
            self._key_input(modifier_vk, False),
            self._key_input(key_vk, False),
            self._key_input(key_vk, True),
            self._key_input(modifier_vk, True),
        ])

    def move(self, screen_x, screen_y):
        """Move the real Windows cursor without clicking."""
        left = self.user32.GetSystemMetrics(
            self.SM_XVIRTUALSCREEN
        )
        top = self.user32.GetSystemMetrics(
            self.SM_YVIRTUALSCREEN
        )
        width = self.user32.GetSystemMetrics(
            self.SM_CXVIRTUALSCREEN
        )
        height = self.user32.GetSystemMetrics(
            self.SM_CYVIRTUALSCREEN
        )

        if width <= 1 or height <= 1:
            return False

        abs_x = int(
            (screen_x - left)
            * 65535
            / (width - 1)
        )
        abs_y = int(
            (screen_y - top)
            * 65535
            / (height - 1)
        )

        abs_x = max(
            0,
            min(
                65535,
                abs_x,
            ),
        )
        abs_y = max(
            0,
            min(
                65535,
                abs_y,
            ),
        )

        common = (
            self.MOUSEEVENTF_ABSOLUTE
            | self.MOUSEEVENTF_VIRTUALDESK
        )

        return self._send([
            _INPUT(
                type=self.INPUT_MOUSE,
                mi=_MOUSEINPUT(
                    dx=abs_x,
                    dy=abs_y,
                    mouseData=0,
                    dwFlags=(
                        common
                        | self.MOUSEEVENTF_MOVE
                    ),
                    time=0,
                    dwExtraInfo=0,
                ),
            ),
        ])

    def click(self, screen_x, screen_y):
        left = self.user32.GetSystemMetrics(
            self.SM_XVIRTUALSCREEN
        )
        top = self.user32.GetSystemMetrics(
            self.SM_YVIRTUALSCREEN
        )
        width = self.user32.GetSystemMetrics(
            self.SM_CXVIRTUALSCREEN
        )
        height = self.user32.GetSystemMetrics(
            self.SM_CYVIRTUALSCREEN
        )

        if width <= 1 or height <= 1:
            return False

        abs_x = int(
            (screen_x - left)
            * 65535
            / (width - 1)
        )
        abs_y = int(
            (screen_y - top)
            * 65535
            / (height - 1)
        )

        abs_x = max(0, min(65535, abs_x))
        abs_y = max(0, min(65535, abs_y))

        common = (
            self.MOUSEEVENTF_ABSOLUTE
            | self.MOUSEEVENTF_VIRTUALDESK
        )

        return self._send([
            _INPUT(
                type=self.INPUT_MOUSE,
                mi=_MOUSEINPUT(
                    dx=abs_x,
                    dy=abs_y,
                    mouseData=0,
                    dwFlags=(
                        common
                        | self.MOUSEEVENTF_MOVE
                    ),
                    time=0,
                    dwExtraInfo=0,
                ),
            ),
            _INPUT(
                type=self.INPUT_MOUSE,
                mi=_MOUSEINPUT(
                    dx=0,
                    dy=0,
                    mouseData=0,
                    dwFlags=self.MOUSEEVENTF_LEFTDOWN,
                    time=0,
                    dwExtraInfo=0,
                ),
            ),
            _INPUT(
                type=self.INPUT_MOUSE,
                mi=_MOUSEINPUT(
                    dx=0,
                    dy=0,
                    mouseData=0,
                    dwFlags=self.MOUSEEVENTF_LEFTUP,
                    time=0,
                    dwExtraInfo=0,
                ),
            ),
        ])


class ChatGPTAdapter:
    """
    v0.06.11

    ChatGPT DOMは「どこを操作するか」の特定だけに使い、
    実際の入力/クリックはWindows SendInputで行う。
    """

    JS_SELECTOR_HELPERS = r"""
function visible(el) {
    if (!el) return false;

    const style = getComputedStyle(el);
    const rect = el.getBoundingClientRect();

    return style.visibility !== 'hidden'
        && style.display !== 'none'
        && Number(style.opacity || 1) !== 0
        && rect.width > 4
        && rect.height > 4
        && rect.bottom > 0
        && rect.top < window.innerHeight;
}

function textAttr(el, name) {
    return (el?.getAttribute?.(name) || '').toLowerCase();
}

function elementInfo(el) {
    if (!el) return null;

    const rect = el.getBoundingClientRect();

    return {
        tag: el.tagName,
        id: el.id || null,
        role: el.getAttribute('role'),
        type: el.getAttribute('type'),
        testid: el.getAttribute('data-testid'),
        aria_label: el.getAttribute('aria-label'),
        placeholder: el.getAttribute('placeholder'),
        aria_disabled: el.getAttribute('aria-disabled'),
        contenteditable: el.getAttribute('contenteditable'),
        disabled: !!el.disabled,
        rect: {
            x: Math.round(rect.x),
            y: Math.round(rect.y),
            width: Math.round(rect.width),
            height: Math.round(rect.height),
            bottom: Math.round(rect.bottom)
        },
        class_sample: (
            el.className || ''
        ).toString().slice(0, 240)
    };
}

function isExcludedArea(el) {
    if (!el) return true;

    return !!el.closest(
        [
            '[role="dialog"]',
            '[aria-modal="true"]',
            'nav',
            'aside',
            'header',
            '[data-testid*="sidebar"]',
            '[class*="sidebar"]',
            '[data-testid*="search"]',
            '[role="search"]'
        ].join(',')
    );
}

function candidateComposerRoot(editor) {
    if (!editor) return null;

    // ChatGPTのComposerはformであることが多い。
    const form = editor.closest('form');
    if (form && visible(form)) {
        return form;
    }

    // formがないUI変更にも備え、入力欄を含みボタンも持つ近い祖先を探す。
    let node = editor.parentElement;

    for (let depth = 0; node && depth < 8; depth++, node = node.parentElement) {
        if (!visible(node)) continue;

        const rect = node.getBoundingClientRect();
        const buttons = Array.from(
            node.querySelectorAll(':scope button')
        ).filter(visible);

        if (
            buttons.length >= 1
            && rect.width >= editor.getBoundingClientRect().width
            && rect.bottom > window.innerHeight * 0.60
        ) {
            return node;
        }
    }

    return null;
}

function composerCandidateScore(editor) {
    if (!editor || !visible(editor)) return -99999;
    if (isExcludedArea(editor)) return -99999;

    const rect = editor.getBoundingClientRect();
    const id = (editor.id || '').toLowerCase();
    const testid = textAttr(editor, 'data-testid');
    const role = textAttr(editor, 'role');
    const placeholder = textAttr(editor, 'placeholder');
    const aria = textAttr(editor, 'aria-label');
    const cls = (editor.className || '').toString().toLowerCase();

    let score = 0;

    // ChatGPTで長期間使われている強い手掛かり。
    if (id === 'prompt-textarea') score += 1500;
    if (testid === 'prompt-textarea') score += 1400;

    if (cls.includes('prosemirror')) score += 250;
    if (editor.getAttribute('contenteditable') === 'true') score += 180;
    if (role === 'textbox') score += 160;

    if (
        placeholder.includes('message')
        || placeholder.includes('メッセージ')
        || aria.includes('message')
        || aria.includes('メッセージ')
        || aria.includes('prompt')
        || aria.includes('プロンプト')
    ) {
        score += 260;
    }

    // メインComposerは通常、画面の下側にある。
    const centerY = rect.top + rect.height / 2;
    const ratioY = centerY / Math.max(window.innerHeight, 1);

    if (ratioY >= 0.58) score += 260;
    if (ratioY >= 0.70) score += 220;
    if (ratioY >= 0.82) score += 180;
    if (ratioY < 0.35) score -= 500;

    // 横幅のある入力欄を優先。
    if (rect.width > 300) score += 120;
    if (rect.width > window.innerWidth * 0.35) score += 120;

    const root = candidateComposerRoot(editor);
    if (root) {
        score += 260;

        // 入力欄の近くに送信系候補があるか。
        const knownSend = root.querySelector(
            [
                'button[data-testid="send-button"]',
                'button[data-testid="composer-submit-button"]',
                'button[aria-label*="Send"]',
                'button[aria-label*="send"]',
                'button[aria-label*="送信"]'
            ].join(',')
        );

        if (knownSend) score += 350;
    } else {
        score -= 250;
    }

    // これらはメイン入力欄として不自然。
    if (editor.closest('[contenteditable="true"] [contenteditable="true"]')) {
        score -= 300;
    }

    return score;
}

function collectComposerCandidates() {
    const selectors = [
        '#prompt-textarea',
        '[data-testid="prompt-textarea"]',
        'div.ProseMirror[contenteditable="true"]',
        'div[contenteditable="true"][role="textbox"]',
        'div[contenteditable="true"][data-virtualkeyboard="true"]',
        'textarea[placeholder*="Message"]',
        'textarea[placeholder*="message"]',
        'textarea[placeholder*="メッセージ"]',
        'textarea'
    ];

    const seen = new Set();
    const result = [];

    for (const selector of selectors) {
        let nodes = [];
        try {
            nodes = Array.from(document.querySelectorAll(selector));
        } catch (_) {}

        for (const el of nodes) {
            if (seen.has(el)) continue;
            seen.add(el);

            if (!visible(el)) continue;

            result.push({
                element: el,
                score: composerCandidateScore(el)
            });
        }
    }

    result.sort((a, b) => b.score - a.score);
    return result;
}

function findComposerBundle() {
    const candidates = collectComposerCandidates();

    if (!candidates.length) {
        return {
            editor: null,
            root: null,
            score: -99999,
            candidates: []
        };
    }

    const best = candidates[0];

    // 低確信なら誤入力を避けるため、あえて使わない。
    if (best.score < 350) {
        return {
            editor: null,
            root: null,
            score: best.score,
            candidates
        };
    }

    return {
        editor: best.element,
        root: candidateComposerRoot(best.element),
        score: best.score,
        candidates
    };
}

function findSendButton(bundle) {
    if (!bundle?.editor || !bundle?.root) return null;

    const root = bundle.root;
    const editorRect = bundle.editor.getBoundingClientRect();

    // 誤クリック防止:
    // 「何となくbutton」「type=submit」は絶対に使わない。
    // ChatGPTの送信ボタンだと確認できる属性だけを許可する。
    const selectors = [
        'button[data-testid="send-button"]',
        'button[data-testid="composer-submit-button"]',
        'button[data-testid*="send-button"]'
    ];

    for (const selector of selectors) {
        const candidates = Array.from(
            root.querySelectorAll(selector)
        );

        for (const button of candidates) {
            if (!visible(button)) continue;

            const rect = button.getBoundingClientRect();
            const verticalDistance = Math.abs(
                (rect.top + rect.height / 2)
                - (editorRect.top + editorRect.height / 2)
            );

            if (
                verticalDistance < 160
                && rect.left > editorRect.left + editorRect.width * 0.40
            ) {
                return button;
            }
        }
    }

    // data-testidが変更された場合の限定fallback。
    // aria-labelが「送信そのもの」の場合だけ許可する。
    const allowedAria = new Set([
        'send',
        'send prompt',
        'send message',
        '送信',
        'プロンプトを送信',
        'メッセージを送信',
        'メッセージを送信する'
    ]);

    const ariaButtons = Array.from(
        root.querySelectorAll('button[aria-label]')
    );

    for (const button of ariaButtons) {
        if (!visible(button)) continue;

        const aria = textAttr(
            button,
            'aria-label'
        ).trim();

        if (!allowedAria.has(aria)) {
            continue;
        }

        const rect = button.getBoundingClientRect();
        const verticalDistance = Math.abs(
            (rect.top + rect.height / 2)
            - (editorRect.top + editorRect.height / 2)
        );

        if (
            verticalDistance < 160
            && rect.left > editorRect.left + editorRect.width * 0.40
        ) {
            return button;
        }
    }

    return null;
}

function findStopButton() {
    const selectors = [
        'button[data-testid="stop-button"]',
        'button[data-testid="stop-generating-button"]',
        'button[aria-label*="Stop streaming"]',
        'button[aria-label*="Stop generating"]',
        'button[aria-label*="Stop"]',
        'button[aria-label*="停止"]'
    ];

    for (const selector of selectors) {
        const candidates = document.querySelectorAll(selector);

        for (const el of candidates) {
            if (visible(el)) return el;
        }
    }

    return null;
}

function findRetryButton() {
    const selectors = [
        'button[data-testid="retry-button"]',
        'button[data-testid="regenerate-button"]',
        'button[data-testid*="retry"]',
        'button[aria-label="Retry"]',
        'button[aria-label="Try again"]',
        'button[aria-label="Regenerate"]',
        'button[aria-label="Regenerate response"]',
        'button[aria-label="再試行"]',
        'button[aria-label="もう一度試す"]',
        'button[aria-label="再生成"]'
    ];

    for (const selector of selectors) {
        const candidates = Array.from(
            document.querySelectorAll(selector)
        );

        for (const button of candidates) {
            if (visible(button)) return button;
        }
    }

    const allowedText = new Set([
        'retry',
        'try again',
        'regenerate',
        'regenerate response',
        '再試行',
        'もう一度試す',
        '再生成',
        '再生成する'
    ]);

    const buttons = Array.from(
        document.querySelectorAll('button')
    );

    for (const button of buttons) {
        if (!visible(button)) continue;

        const label = (
            button.innerText
            || button.textContent
            || ''
        )
            .replace(/\s+/g, ' ')
            .trim()
            .toLowerCase();

        if (!allowedText.has(label)) continue;

        // 誤クリック防止:
        // ChatGPT本文領域またはassistantメッセージ内だけを許可。
        const inMain = !!button.closest(
            [
                'main',
                '[role="main"]',
                '[data-message-author-role="assistant"]',
                '[class*="data-virtualized-turn-content"]'
            ].join(',')
        );

        if (inMain) return button;
    }

    return null;
}

function detectGenerationError() {
    const messages = roleMessageNodes(
        'assistant'
    ).nodes;

    const last = messages.length
        ? messages[messages.length - 1]
        : null;

    const lastText = (
        last?.innerText
        || last?.textContent
        || ''
    ).toLowerCase();

    const alertText = Array.from(
        document.querySelectorAll('[role="alert"]')
    )
        .filter(visible)
        .map(el => (
            el.innerText
            || el.textContent
            || ''
        ))
        .join('\n')
        .toLowerCase();

    const retry = findRetryButton();
    let retryContext = '';

    if (retry) {
        const container = retry.closest(
            [
                '[data-message-author-role="assistant"]',
                '[class*="data-virtualized-turn-content"]',
                'main',
                '[role="main"]'
            ].join(',')
        );

        retryContext = (
            container?.innerText
            || container?.textContent
            || ''
        )
            .slice(-4000)
            .toLowerCase();
    }

    const haystack = [
        lastText.slice(-4000),
        alertText.slice(-4000),
        retryContext
    ].join('\n');

    const patterns = [
        ['timeout', [
            'timed out',
            'request timed out',
            'response timed out',
            'timeout while',
            'タイムアウト'
        ]],
        ['network', [
            'network error',
            'connection error',
            'error in message stream',
            'ネットワークエラー',
            '接続エラー'
        ]],
        ['generation', [
            'something went wrong',
            'there was an error generating a response',
            'failed to generate',
            'unable to generate',
            'internal server error',
            '応答の生成中にエラー',
            '回答の生成中にエラー',
            'エラーが発生しました',
            '問題が発生しました'
        ]]
    ];

    for (const [kind, values] of patterns) {
        for (const pattern of values) {
            if (haystack.includes(pattern)) {
                return {
                    present: true,
                    kind: kind,
                    retry_available: !!retry
                };
            }
        }
    }

    return {
        present: false,
        kind: null,
        retry_available: !!retry
    };
}

function visibleRecoveryText() {
    const parts = [];

    const assistants = roleMessageNodes(
        'assistant'
    ).nodes.slice(
        -2
    );

    for (const el of assistants) {
        if (!visible(el)) continue;
        parts.push(el.innerText || el.textContent || '');
    }

    const notices = Array.from(
        document.querySelectorAll(
            '[role="alert"], [role="status"]'
        )
    );

    for (const el of notices) {
        if (!visible(el)) continue;
        parts.push(el.innerText || el.textContent || '');
    }

    const main = document.querySelector('main, [role="main"]');

    if (main) {
        const text = main.innerText || main.textContent || '';
        parts.push(text.slice(-10000));
    }

    return parts.join('\n')
        .replace(/\s+/g, ' ')
        .trim()
        .toLowerCase();
}

function detectDeliveryTimeoutMessage() {
    const text = visibleRecoveryText();

    const patterns = [
        'メッセージ配信がタイムアウトしました',
        'もう一度お試しください',
        'message delivery timed out',
        'message stream timed out',
        'request timed out',
        'response timed out'
    ];

    const present = patterns.some(
        pattern => text.includes(pattern.toLowerCase())
    );

    return {
        present,
        text_sample: present ? text.slice(-1600) : ''
    };
}

function detectConnectionInterruptedMessage() {
    const text = visibleRecoveryText();

    const patterns = [
        '接続が中断されました。回答の完了を待っています',
        '接続が中断されました',
        '回答の完了を待っています',
        'connection interrupted',
        'waiting for the response to complete',
        'waiting for response to complete'
    ];

    const present = patterns.some(
        pattern => text.includes(pattern.toLowerCase())
    );

    return {
        present,
        text_sample: present ? text.slice(-1600) : ''
    };
}

function hasRateLimitText() {
    const text = (document.body?.innerText || '').toLowerCase();

    const patterns = [
        'you have reached your limit',
        'usage limit reached',
        'rate limit exceeded',
        'too many requests',
        '利用上限に達',
        '上限に達しました'
    ];

    return patterns.some(pattern => text.includes(pattern));
}

function composerText(editor) {
    if (!editor) return '';

    if (
        editor.tagName === 'TEXTAREA'
        || editor.tagName === 'INPUT'
    ) {
        return editor.value || '';
    }

    return (editor.innerText || editor.textContent || '')
        .replace(/\u200B/g, '')
        .trim();
}

function uniqueElements(items) {
    return Array.from(
        new Set(
            (items || []).filter(Boolean)
        )
    );
}

function queryOpenShadowRoots(selector) {
    const found = [];

    const visit = root => {
        if (!root?.querySelectorAll) return;

        let direct = [];

        try {
            direct = Array.from(
                root.querySelectorAll(selector)
            );
        } catch (_) {}

        found.push(...direct);

        let elements = [];

        try {
            elements = Array.from(
                root.querySelectorAll('*')
            );
        } catch (_) {}

        for (const element of elements) {
            if (element.shadowRoot) {
                visit(
                    element.shadowRoot
                );
            }
        }
    };

    visit(document);

    return uniqueElements(found);
}

function directRoleNodes(role) {
    const selectors = [
        `[data-message-author-role="${role}"]`,
        `[data-author="${role}"]`,
        `[data-role="${role}"]`,
        `[data-testid*="${role}-message"]`,
        `[data-testid*="message-${role}"]`
    ];

    const found = [];

    for (const selector of selectors) {
        try {
            found.push(
                ...document.querySelectorAll(
                    selector
                )
            );
        } catch (_) {}
    }

    return uniqueElements(found);
}

function shadowRoleNodes(role) {
    const selectors = [
        `[data-message-author-role="${role}"]`,
        `[data-author="${role}"]`,
        `[data-role="${role}"]`,
        `[data-testid*="${role}-message"]`,
        `[data-testid*="message-${role}"]`
    ];

    const found = [];

    for (const selector of selectors) {
        found.push(
            ...queryOpenShadowRoots(
                selector
            )
        );
    }

    return uniqueElements(found);
}

function conversationTurnNodes() {
    const selectors = [
        '[data-testid^="conversation-turn-"]',
        '[data-testid*="conversation-turn"]',
        'article[data-testid*="turn"]'
    ];

    const found = [];

    for (const selector of selectors) {
        try {
            found.push(
                ...document.querySelectorAll(
                    selector
                )
            );
        } catch (_) {}
    }

    if (!found.length) {
        for (const selector of selectors) {
            found.push(
                ...queryOpenShadowRoots(
                    selector
                )
            );
        }
    }

    return uniqueElements(found);
}

function classifyConversationTurn(turn) {
    if (!turn) return 'unknown';

    const explicitUser = turn.querySelector?.(
        [
            '[data-message-author-role="user"]',
            '[data-author="user"]',
            '[data-role="user"]',
            '[data-testid*="user-message"]'
        ].join(',')
    );

    if (explicitUser) return 'user';

    const explicitAssistant = turn.querySelector?.(
        [
            '[data-message-author-role="assistant"]',
            '[data-author="assistant"]',
            '[data-role="assistant"]',
            '[data-testid*="assistant-message"]'
        ].join(',')
    );

    if (explicitAssistant) return 'assistant';

    // Current ChatGPT assistant responses normally contain a markdown/prose
    // body, while user bubbles usually do not.
    const markdown = turn.querySelector?.(
        [
            '.markdown',
            '[class*="markdown"]',
            '.prose',
            '[class*="prose"]'
        ].join(',')
    );

    if (markdown) return 'assistant';

    const text = String(
        turn.innerText
        || turn.textContent
        || ''
    ).trim();

    if (!text) return 'unknown';

    // User turns commonly expose an edit/copy action near the user bubble.
    const userLikeAction = Array.from(
        turn.querySelectorAll?.(
            'button[aria-label], button[data-testid]'
        ) || []
    ).some(button => {
        const label = (
            button.getAttribute('aria-label')
            || button.getAttribute('data-testid')
            || ''
        ).toLowerCase();

        return (
            label.includes('edit')
            || label.includes('編集')
            || label.includes('user-message')
        );
    });

    if (userLikeAction) return 'user';

    // If a conversation-turn exists but has no user markers and contains
    // response action buttons, treat it as assistant.
    const assistantLikeAction = Array.from(
        turn.querySelectorAll?.(
            'button[aria-label], button[data-testid]'
        ) || []
    ).some(button => {
        const label = (
            button.getAttribute('aria-label')
            || button.getAttribute('data-testid')
            || ''
        ).toLowerCase();

        return (
            label.includes('regenerate')
            || label.includes('good response')
            || label.includes('bad response')
            || label.includes('copy response')
            || label.includes('response')
        );
    });

    if (assistantLikeAction) {
        return 'assistant';
    }

    return 'unknown';
}

function outermostClassContains(needle) {
    let nodes = [];

    try {
        nodes = Array.from(
            document.querySelectorAll(
                `[class*="${needle}"]`
            )
        );
    } catch (_) {}

    return nodes.filter(node => {
        let parent = node.parentElement;

        while (parent) {
            const cls = String(
                parent.className
                || ''
            );

            if (
                cls.includes(
                    needle
                )
            ) {
                return false;
            }

            parent = parent.parentElement;
        }

        return true;
    });
}

function virtualizedTurnWrappers() {
    let nodes = [];

    try {
        nodes = Array.from(
            document.querySelectorAll(
                '[class*="data-virtualized-turn-content"]'
            )
        );
    } catch (_) {}

    return uniqueElements(
        nodes
    );
}

function firstMarkerIndex(text, markers) {
    let bestIndex = -1;
    let bestMarker = '';

    for (const marker of markers) {
        const index = text.indexOf(
            marker
        );

        if (
            index >= 0
            && (
                bestIndex < 0
                || index < bestIndex
            )
        ) {
            bestIndex = index;
            bestMarker = marker;
        }
    }

    return {
        index: bestIndex,
        marker: bestMarker
    };
}

function parseVirtualizedTurn(turn) {
    const raw = String(
        turn?.innerText
        || turn?.textContent
        || ''
    )
        .replace(
            /\r/g,
            ''
        )
        .trim();

    const userHit = firstMarkerIndex(
        raw,
        [
            'あなたの発言:',
            'You said:',
            'User:'
        ]
    );

    const assistantHit = firstMarkerIndex(
        raw,
        [
            'ChatGPT の発言:',
            'ChatGPT said:',
            'Assistant:'
        ]
    );

    let userText = '';
    let assistantText = '';

    if (
        userHit.index >= 0
    ) {
        const start = (
            userHit.index
            + userHit.marker.length
        );

        const end = (
            assistantHit.index >= 0
            && assistantHit.index > start
        )
            ? assistantHit.index
            : raw.length;

        userText = raw
            .slice(
                start,
                end
            )
            .trim();
    }

    if (
        assistantHit.index >= 0
    ) {
        assistantText = raw
            .slice(
                assistantHit.index
                + assistantHit.marker.length
            )
            .trim();
    }

    return {
        node: turn,
        raw,
        has_user: userHit.index >= 0,
        has_assistant: assistantHit.index >= 0,
        user_text: userText,
        assistant_text: assistantText
    };
}

function virtualizedConversationTurns() {
    return virtualizedTurnWrappers()
        .map(
            parseVirtualizedTurn
        )
        .filter(
            item => (
                item.has_user
                || item.has_assistant
            )
        );
}

function fallbackRoleNodes(role) {
    const turns = conversationTurnNodes();

    const classified = turns.filter(
        turn => (
            classifyConversationTurn(turn)
            === role
        )
    );

    if (classified.length) {
        return classified;
    }

    if (role === 'user') {
        const userGroups = outermostClassContains(
            'group/user-message'
        );

        if (userGroups.length) {
            return userGroups;
        }

        return virtualizedConversationTurns()
            .filter(
                item => item.has_user
            )
            .map(
                item => item.node
            );
    }

    if (role === 'assistant') {
        return virtualizedConversationTurns()
            .filter(
                item => (
                    item.has_assistant
                    && item.assistant_text.length > 0
                )
            )
            .map(
                item => item.node
            );
    }

    return [];
}

function roleMessageNodes(role) {
    const direct = directRoleNodes(
        role
    );

    if (direct.length) {
        return {
            nodes: direct,
            mode: 'direct-role'
        };
    }

    const shadow = shadowRoleNodes(
        role
    );

    if (shadow.length) {
        return {
            nodes: shadow,
            mode: 'shadow-role'
        };
    }

    const fallback = fallbackRoleNodes(
        role
    );

    let mode = 'not-found';

    if (fallback.length) {
        if (
            role === 'user'
            && outermostClassContains(
                'group/user-message'
            ).length
        ) {
            mode = 'user-message-class';
        } else if (
            virtualizedConversationTurns().length
        ) {
            mode = 'virtualized-turn-labels';
        } else {
            mode = 'conversation-turn-fallback';
        }
    }

    return {
        nodes: fallback,
        mode
    };
}

function userMessageCount() {
    return roleMessageNodes(
        'user'
    ).nodes.length;
}

function assistantMessageCount() {
    return roleMessageNodes(
        'assistant'
    ).nodes.length;
}

function messageDetectionMode() {
    const user = roleMessageNodes(
        'user'
    );
    const assistant = roleMessageNodes(
        'assistant'
    );

    return {
        user: user.mode,
        assistant: assistant.mode,
        turns: conversationTurnNodes().length,
        virtualized_turns: virtualizedConversationTurns().length,
        user_groups: outermostClassContains(
            'group/user-message'
        ).length
    };
}

function compactDomProbe() {
    const main = (
        document.querySelector('main')
        || document.querySelector('[role="main"]')
        || null
    );

    const bodyText = String(
        document.body?.innerText
        || document.body?.textContent
        || ''
    );

    const mainText = String(
        main?.innerText
        || main?.textContent
        || ''
    );

    return {
        body_text_length: bodyText.length,
        main_text_length: mainText.length,
        main_count: document.querySelectorAll(
            'main, [role="main"]'
        ).length,
        article_count: document.querySelectorAll(
            'article'
        ).length,
        role_attr_count: document.querySelectorAll(
            '[data-message-author-role]'
        ).length,
        author_attr_count: document.querySelectorAll(
            '[data-author]'
        ).length,
        data_role_count: document.querySelectorAll(
            '[data-role]'
        ).length,
        testid_count: document.querySelectorAll(
            '[data-testid]'
        ).length,
        iframe_count: document.querySelectorAll(
            'iframe'
        ).length,
        turn_count: conversationTurnNodes().length,
        virtualized_turn_count: virtualizedConversationTurns().length,
        user_group_count: outermostClassContains(
            'group/user-message'
        ).length
    };
}

function detailedDomSurvey() {
    const probe = compactDomProbe();

    const testidCounts = {};

    for (
        const el of Array.from(
            document.querySelectorAll(
                '[data-testid]'
            )
        )
    ) {
        const key = String(
            el.getAttribute(
                'data-testid'
            )
            || ''
        ).trim();

        if (!key) continue;

        testidCounts[key] = (
            testidCounts[key]
            || 0
        ) + 1;
    }

    const testids = Object.entries(
        testidCounts
    )
        .sort(
            (a, b) => (
                b[1] - a[1]
            )
        )
        .slice(
            0,
            80
        )
        .map(
            ([name, count]) => ({
                name,
                count
            })
        );

    const interesting = [];

    const roots = Array.from(
        document.querySelectorAll(
            [
                'main *',
                '[role="main"] *',
                'article',
                '[data-testid]',
                '[data-message-author-role]',
                '[data-author]',
                '[data-role]'
            ].join(',')
        )
    );

    const seen = new Set();

    for (const el of roots) {
        if (
            !el
            || seen.has(el)
        ) {
            continue;
        }

        seen.add(el);

        const text = String(
            el.innerText
            || el.textContent
            || ''
        )
            .replace(
                /\s+/g,
                ' '
            )
            .trim();

        if (
            !text
            || text.length > 5000
        ) {
            continue;
        }

        const testid = String(
            el.getAttribute?.(
                'data-testid'
            )
            || ''
        );

        const authorRole = String(
            el.getAttribute?.(
                'data-message-author-role'
            )
            || ''
        );

        const dataAuthor = String(
            el.getAttribute?.(
                'data-author'
            )
            || ''
        );

        const dataRole = String(
            el.getAttribute?.(
                'data-role'
            )
            || ''
        );

        const role = String(
            el.getAttribute?.(
                'role'
            )
            || ''
        );

        const cls = String(
            el.className
            || ''
        );

        const searchable = (
            testid
            + ' '
            + authorRole
            + ' '
            + dataAuthor
            + ' '
            + dataRole
            + ' '
            + role
            + ' '
            + cls
        ).toLowerCase();

        const structurallyInteresting = (
            el.tagName === 'ARTICLE'
            || el.tagName === 'SECTION'
            || searchable.includes(
                'message'
            )
            || searchable.includes(
                'turn'
            )
            || searchable.includes(
                'assistant'
            )
            || searchable.includes(
                'user'
            )
            || searchable.includes(
                'conversation'
            )
        );

        if (
            !structurallyInteresting
        ) {
            continue;
        }

        const rect = el.getBoundingClientRect();

        interesting.push({
            tag: el.tagName,
            id: el.id || '',
            testid,
            author_role: authorRole,
            data_author: dataAuthor,
            data_role: dataRole,
            role,
            class_sample: cls.slice(
                0,
                180
            ),
            text_length: text.length,
            text_sample: text.slice(
                0,
                240
            ),
            rect: {
                x: Math.round(
                    rect.x
                ),
                y: Math.round(
                    rect.y
                ),
                width: Math.round(
                    rect.width
                ),
                height: Math.round(
                    rect.height
                )
            }
        });

        if (
            interesting.length >= 60
        ) {
            break;
        }
    }

    const iframes = Array.from(
        document.querySelectorAll(
            'iframe'
        )
    )
        .slice(
            0,
            20
        )
        .map(
            frame => {
                let accessible = false;
                let childBodyLength = null;

                try {
                    accessible = !!(
                        frame.contentDocument
                    );

                    if (
                        frame.contentDocument
                    ) {
                        childBodyLength = String(
                            frame.contentDocument
                                .body
                                ?.innerText
                            || ''
                        ).length;
                    }
                } catch (_) {}

                return {
                    src: String(
                        frame.getAttribute(
                            'src'
                        )
                        || ''
                    ).slice(
                        0,
                        300
                    ),
                    title: String(
                        frame.getAttribute(
                            'title'
                        )
                        || ''
                    ).slice(
                        0,
                        160
                    ),
                    accessible,
                    body_text_length: childBodyLength
                };
            }
        );

    return {
        probe,
        testids,
        interesting,
        iframes
    };
}

function hashString(text) {
    // FNV-1a-ish 32bit hash.
    let hash = 2166136261;

    for (let i = 0; i < text.length; i++) {
        hash ^= text.charCodeAt(i);
        hash = Math.imul(hash, 16777619);
    }

    return (hash >>> 0).toString(16);
}

function latestAssistantSnapshot() {
    const detection = roleMessageNodes(
        'assistant'
    );
    const messages = detection.nodes;

    if (!messages.length) {
        return {
            count: 0,
            length: 0,
            fingerprint: 'none',
            mode: detection.mode
        };
    }

    const last = messages[
        messages.length - 1
    ];

    let text = (
        last.innerText
        || last.textContent
        || ''
    )
        .replace(/\s+/g, ' ')
        .trim();

    if (
        detection.mode
        === 'virtualized-turn-labels'
    ) {
        const parsed = parseVirtualizedTurn(
            last
        );

        if (
            parsed.assistant_text
        ) {
            text = parsed.assistant_text
                .replace(
                    /\s+/g,
                    ' '
                )
                .trim();
        }
    }

    // 本文そのものはPython側へ返さない。
    // 完了判定fingerprintは回答テキストだけを使う。
    // reasoning/analysis UIを開閉した時のDOMノード数やinnerHTML長の
    // 揺れで、回答完了が永遠に安定しない問題を避ける。
    const stableText = text
        .replace(
            /\s+/g,
            ' '
        )
        .trim();

    return {
        count: messages.length,
        length: stableText.length,
        fingerprint: hashString(
            stableText
        ),
        mode: detection.mode
    };
}

function assistantLooksBusy() {
    if (findStopButton()) return true;

    const messages = roleMessageNodes(
        'assistant'
    ).nodes;

    if (messages.length) {
        const last = messages[messages.length - 1];

        if (
            last.matches?.('[aria-busy="true"]')
            || last.querySelector?.('[aria-busy="true"]')
            || last.matches?.('[data-streaming="true"]')
            || last.querySelector?.('[data-streaming="true"]')
            || last.matches?.('[data-is-streaming="true"]')
            || last.querySelector?.('[data-is-streaming="true"]')
        ) {
            return true;
        }
    }

    return false;
}

function placeCaretAtEnd(editor) {
    try {
        const selection = window.getSelection();
        const range = document.createRange();

        range.selectNodeContents(editor);
        range.collapse(false);

        selection.removeAllRanges();
        selection.addRange(range);
    } catch (_) {}
}

function replaceComposerText(editor, text) {
    editor.focus();

    if (
        editor.tagName === 'TEXTAREA'
        || editor.tagName === 'INPUT'
    ) {
        const proto = editor.tagName === 'TEXTAREA'
            ? HTMLTextAreaElement.prototype
            : HTMLInputElement.prototype;

        const descriptor = Object.getOwnPropertyDescriptor(
            proto,
            'value'
        );

        if (descriptor?.set) {
            descriptor.set.call(editor, text);
        } else {
            editor.value = text;
        }

        editor.dispatchEvent(
            new InputEvent('input', {
                bubbles: true,
                inputType: 'insertText',
                data: text
            })
        );

        editor.dispatchEvent(
            new Event('change', {
                bubbles: true
            })
        );

        return {
            method: 'native-value-setter',
            resulting_text: composerText(editor)
        };
    }

    // contenteditable / ProseMirror
    try {
        editor.focus();

        const selection = window.getSelection();
        const range = document.createRange();

        range.selectNodeContents(editor);
        selection.removeAllRanges();
        selection.addRange(range);

        document.execCommand(
            'delete',
            false,
            null
        );

        const inserted = document.execCommand(
            'insertText',
            false,
            text
        );

        if (inserted) {
            placeCaretAtEnd(editor);

            editor.dispatchEvent(
                new InputEvent('input', {
                    bubbles: true,
                    inputType: 'insertText',
                    data: text
                })
            );

            editor.dispatchEvent(
                new Event('change', {
                    bubbles: true
                })
            );

            return {
                method: 'execCommand-insertText',
                resulting_text: composerText(editor)
            };
        }
    } catch (_) {}

    // 最終fallback。選ばれたComposerの中だけを書き換える。
    editor.replaceChildren();

    const lines = text.split('\n');

    for (const line of lines) {
        const p = document.createElement('p');

        if (line.length) {
            p.textContent = line;
        } else {
            p.appendChild(
                document.createElement('br')
            );
        }

        editor.appendChild(p);
    }

    editor.dispatchEvent(
        new InputEvent('input', {
            bubbles: true,
            inputType: 'insertText',
            data: text
        })
    );

    editor.dispatchEvent(
        new Event('change', {
            bubbles: true
        })
    );

    placeCaretAtEnd(editor);

    return {
        method: 'composer-dom-fallback',
        resulting_text: composerText(editor)
    };
}

function temporaryHighlight(el, color, label) {
    if (!el) return;

    const oldOutline = el.style.outline;
    const oldOutlineOffset = el.style.outlineOffset;
    const oldTitle = el.getAttribute('title');

    el.style.outline = `4px solid ${color}`;
    el.style.outlineOffset = '3px';

    if (label) {
        el.setAttribute('title', label);
    }

    setTimeout(() => {
        el.style.outline = oldOutline;
        el.style.outlineOffset = oldOutlineOffset;

        if (oldTitle === null) {
            el.removeAttribute('title');
        } else {
            el.setAttribute('title', oldTitle);
        }
    }, 2500);
}
"""


    def __init__(self, web_view: QWebEngineView):
        self.web_view = web_view
        self.page = web_view.page()

        self.native = None
        if sys.platform.startswith("win"):
            try:
                self.native = _WindowsNativeInput()
            except Exception:
                self.native = None

    def inspect_state(self, callback):
        js = self.JS_SELECTOR_HELPERS + r"""
JSON.stringify((() => {
    try {
        const bundle = findComposerBundle();
        const editor = bundle.editor;
        const send = findSendButton(bundle);
        const snapshot = latestAssistantSnapshot();
        const generating = assistantLooksBusy();
        const generationError = detectGenerationError();
        const deliveryTimeout = detectDeliveryTimeoutMessage();
        const connectionInterrupted = detectConnectionInterruptedMessage();
        const messageDetection = messageDetectionMode();
        const domProbe = compactDomProbe();

        return {
            ok: !!editor,
            editor_ready: !!editor
                && !editor.disabled
                && editor.getAttribute('aria-disabled') !== 'true',
            editor_score: bundle.score,
            editor_text_length: composerText(editor).length,
            send_visible: !!send,
            send_enabled: !!send
                && !send.disabled
                && send.getAttribute('aria-disabled') !== 'true',
            generating: generating,
            rate_limited: hasRateLimitText(),
            generation_error: generationError.present,
            generation_error_kind: generationError.kind,
            retry_available: generationError.retry_available,
            delivery_timeout: deliveryTimeout.present,
            delivery_timeout_text: deliveryTimeout.text_sample,
            connection_interrupted: connectionInterrupted.present,
            connection_interrupted_text: connectionInterrupted.text_sample,
            href: location.href,
            user_message_count: userMessageCount(),
            assistant_message_count: snapshot.count,
            assistant_length: snapshot.length,
            assistant_fingerprint: snapshot.fingerprint,
            assistant_detection_mode: snapshot.mode || messageDetection.assistant,
            user_detection_mode: messageDetection.user,
            conversation_turn_count: messageDetection.turns,
            virtualized_turn_count: messageDetection.virtualized_turns,
            user_group_count: messageDetection.user_groups,
            dom_body_text_length: domProbe.body_text_length,
            dom_main_text_length: domProbe.main_text_length,
            dom_main_count: domProbe.main_count,
            dom_article_count: domProbe.article_count,
            dom_role_attr_count: domProbe.role_attr_count,
            dom_author_attr_count: domProbe.author_attr_count,
            dom_data_role_count: domProbe.data_role_count,
            dom_testid_count: domProbe.testid_count,
            dom_iframe_count: domProbe.iframe_count
        };
    } catch (e) {
        return {
            ok: false,
            error: String(e)
        };
    }
})())
"""
        self.page.runJavaScript(
            js,
            lambda value: callback(self._as_dict(value)),
        )

    def diagnose(self, callback):
        """
        Focused ChatGPT diagnostic.
        Avoid dumping the whole page DOM; report only completion signals and
        the latest assistant turn / Python attachment area.
        """
        js = self.JS_SELECTOR_HELPERS + "\n" + COMPOSER_LAB_JS + r"""
JSON.stringify((() => {
    try {
        const bundle = findComposerBundle();
        const editor = bundle.editor;
        const root = bundle.root;
        const send = findSendButton(bundle);
        const stop = findStopButton();
        const snapshot = latestAssistantSnapshot();
        const messageDetection = messageDetectionMode();
        const domProbe = compactDomProbe();

        const generationError = detectGenerationError();
        const deliveryTimeout = detectDeliveryTimeoutMessage();
        const connectionInterrupted = detectConnectionInterruptedMessage();
        const retryButton = findRetryButton();
        const retryRect = retryButton
            ? retryButton.getBoundingClientRect()
            : null;

        const retryText = retryButton
            ? String(
                retryButton.innerText
                || retryButton.textContent
                || retryButton.getAttribute?.('aria-label')
                || ''
            )
                .replace(/\s+/g, ' ')
                .trim()
                .slice(0, 300)
            : '';

        const retryAriaLabel = retryButton
            ? String(
                retryButton.getAttribute?.('aria-label')
                || ''
            ).slice(0, 300)
            : '';

        const retryTestId = retryButton
            ? String(
                retryButton.getAttribute?.('data-testid')
                || ''
            ).slice(0, 300)
            : '';

        let retryContext = '';

        if (retryButton) {
            const container = retryButton.closest(
                [
                    '[data-message-author-role="assistant"]',
                    '[class*="data-virtualized-turn-content"]',
                    '[role="alert"]',
                    '[role="status"]',
                    'main',
                    '[role="main"]'
                ].join(',')
            );

            retryContext = String(
                container?.innerText
                || container?.textContent
                || ''
            )
                .replace(/\s+/g, ' ')
                .trim()
                .slice(-1600);
        }

        const handoffDetection = roleMessageNodes(
            'assistant'
        );
        const handoffMessages = handoffDetection.nodes;
        const HANDOFF_START = '<<<CHAPPY_NEXT>>>';
        const HANDOFF_END = '<<<END_CHAPPY_NEXT>>>';

        const handoffAssistantText = message => {
            let text = String(
                message?.innerText
                || message?.textContent
                || ''
            );

            if (
                handoffDetection.mode
                === 'virtualized-turn-labels'
            ) {
                const parsed = parseVirtualizedTurn(
                    message
                );

                if (
                    parsed.assistant_text
                ) {
                    text = parsed.assistant_text;
                }
            }

            return text;
        };

        let handoffProbe = {
            found: false,
            source: 'none',
            source_offset: null,
            prompt_length: 0,
            reason: 'assistant_not_found',
            detection_mode: handoffDetection.mode,
            assistant_count: handoffMessages.length
        };

        if (
            handoffMessages.length
        ) {
            let latestReason = 'start_marker_missing';

            for (
                let index = handoffMessages.length - 1;
                index >= 0;
                index--
            ) {
                const text = handoffAssistantText(
                    handoffMessages[index]
                );

                const start = text.lastIndexOf(
                    HANDOFF_START
                );

                if (start < 0) {
                    continue;
                }

                const bodyStart = (
                    start
                    + HANDOFF_START.length
                );

                const end = text.indexOf(
                    HANDOFF_END,
                    bodyStart
                );

                if (end < 0) {
                    if (
                        index
                        === handoffMessages.length - 1
                    ) {
                        latestReason = 'end_marker_missing';
                    }
                    continue;
                }

                const prompt = text
                    .slice(
                        bodyStart,
                        end
                    )
                    .trim()
                    .slice(
                        0,
                        12000
                    );

                if (!prompt) {
                    if (
                        index
                        === handoffMessages.length - 1
                    ) {
                        latestReason = 'empty_marker';
                    }
                    continue;
                }

                const sourceOffset = (
                    handoffMessages.length - 1 - index
                );

                handoffProbe = {
                    found: true,
                    source: sourceOffset === 0
                        ? 'latest'
                        : 'history',
                    source_offset: sourceOffset,
                    prompt_length: prompt.length,
                    reason: sourceOffset === 0
                        ? 'found_latest'
                        : 'found_history',
                    detection_mode: handoffDetection.mode,
                    assistant_count: handoffMessages.length
                };
                break;
            }

            if (!handoffProbe.found) {
                handoffProbe.reason = latestReason;
            }
        }

        const completion = {
            editor_found: !!editor,
            editor_ready: !!editor
                && !editor.disabled
                && editor.getAttribute('aria-disabled') !== 'true',
            editor_score: bundle.score,
            editor_text_length: composerText(editor).length,
            send_visible: !!send,
            send_enabled: !!send
                && !send.disabled
                && send.getAttribute('aria-disabled') !== 'true',
            stop_visible: !!stop,
            generating: assistantLooksBusy(),
            assistant_count: snapshot.count,
            assistant_length: snapshot.length,
            assistant_fingerprint: snapshot.fingerprint,
            assistant_detection_mode: snapshot.mode
                || messageDetection.assistant,
            user_count: userMessageCount(),
            user_detection_mode: messageDetection.user
        };

        // --------------------------------------------------------
        // Latest assistant turn only.
        // --------------------------------------------------------
        const assistantMarkers = [
            'ChatGPT の発言:',
            'ChatGPT said:',
            'Assistant:'
        ];

        const textOf = element => String(
            element?.innerText
            || element?.textContent
            || ''
        );

        const markerCount = element => {
            const text = textOf(element);
            let count = 0;

            for (const marker of assistantMarkers) {
                let start = 0;

                while (true) {
                    const index = text.indexOf(
                        marker,
                        start
                    );

                    if (index < 0) {
                        break;
                    }

                    count++;
                    start = index + marker.length;
                }
            }

            return count;
        };

        const hasAssistant = element => (
            markerCount(element) > 0
        );

        const directTurns = Array.from(
            document.querySelectorAll(
                '[data-virtualized-turn-content]'
            )
        ).filter(
            hasAssistant
        );

        const classTurns = Array.from(
            document.querySelectorAll(
                '[class*="data-virtualized-turn-content"]'
            )
        ).filter(
            hasAssistant
        );

        const rawTurns = (
            directTurns.length
                ? directTurns
                : classTurns
        );

        const singleTurns = rawTurns.filter(
            turn => markerCount(turn) === 1
        );

        const turns = (
            singleTurns.length
                ? singleTurns
                : rawTurns
        );

        let latestTurn = (
            turns.length
                ? turns[turns.length - 1]
                : null
        );

        if (!latestTurn) {
            const assistantNodes = roleMessageNodes(
                'assistant'
            ).nodes;

            if (assistantNodes.length) {
                latestTurn = assistantNodes[
                    assistantNodes.length - 1
                ];
            }
        }

        const latestRect = latestTurn
            ? latestTurn.getBoundingClientRect()
            : null;

        const latestText = textOf(
            latestTurn
        );

        const filenameRegexGlobal = (
            /([A-Za-z0-9_().\-\u3000-\u9fff]+\.py)\b/gi
        );

        const uniqueNames = text => {
            const found = [];
            const seen = new Set();

            for (
                const match
                of String(
                    text
                    || ''
                ).matchAll(
                    filenameRegexGlobal
                )
            ) {
                const name = String(
                    match[1]
                    || ''
                ).trim();

                const key = name.toLowerCase();

                if (
                    name
                    && !seen.has(
                        key
                    )
                ) {
                    seen.add(
                        key
                    );
                    found.push(
                        name
                    );
                }
            }

            return found;
        };

        const isDownloadButton = element => {
            if (!element) {
                return false;
            }

            const combined = [
                element.getAttribute?.(
                    'aria-label'
                ),
                element.getAttribute?.(
                    'title'
                ),
                element.innerText,
                element.textContent
            ]
                .filter(Boolean)
                .join(' ')
                .toLowerCase();

            return (
                combined.includes(
                    'ファイルをダウンロード'
                )
                || combined.includes(
                    'download file'
                )
                || combined.trim() === 'download'
            );
        };

        const latestElements = latestTurn
            ? Array.from(
                latestTurn.querySelectorAll(
                    'a,button,div,span,[role="link"],[role="button"]'
                )
            )
            : [];

        const downloadButtons = latestElements.filter(
            isDownloadButton
        );

        const downloadButtonNames = [];
        const buttonNameSeen = new Set();

        for (const button of downloadButtons) {
            let current = button;
            let depth = 0;
            let resolved = '';

            while (
                current
                && depth < 8
                && (
                    !latestTurn
                    || latestTurn.contains(
                        current
                    )
                )
            ) {
                const names = uniqueNames(
                    [
                        current.innerText,
                        current.textContent,
                        current.getAttribute?.(
                            'aria-label'
                        ),
                        current.getAttribute?.(
                            'title'
                        )
                    ]
                        .filter(Boolean)
                        .join(' ')
                );

                if (names.length === 1) {
                    resolved = names[0];
                    break;
                }

                current = current.parentElement;
                depth++;
            }

            if (
                resolved
                && !buttonNameSeen.has(
                    resolved.toLowerCase()
                )
            ) {
                buttonNameSeen.add(
                    resolved.toLowerCase()
                );
                downloadButtonNames.push(
                    resolved
                );
            }
        }

        // Compact file-card candidates. This mirrors the production
        // scanner enough to tell whether 4 separate files are distinguishable.
        const cardNames = [];
        const cardSeen = new Set();

        for (const element of latestElements) {
            if (
                element.closest?.(
                    'pre,code'
                )
            ) {
                continue;
            }

            const text = String(
                element.innerText
                || element.textContent
                || ''
            )
                .replace(
                    /\s+/g,
                    ' '
                )
                .trim();

            if (
                !text
                || text.length > 220
                || text.includes(
                    '# CHAPPY_HUB_TARGET'
                )
                || text.includes(
                    '# CHAPPY_HUB_RESTART'
                )
            ) {
                continue;
            }

            const names = uniqueNames(
                text
            );

            if (
                names.length !== 1
            ) {
                continue;
            }

            const rect = element.getBoundingClientRect();

            if (
                rect.width < 40
                || rect.height < 18
                || rect.height > 360
            ) {
                continue;
            }

            const name = names[0];
            const key = name.toLowerCase();

            if (
                !cardSeen.has(
                    key
                )
            ) {
                cardSeen.add(
                    key
                );
                cardNames.push(
                    name
                );
            }
        }

        // Look for UI elements suggesting an opened analysis/thinking area.
        // Only attributes/classes are sampled; answer body text is not copied.
        const analysisLike = [];

        if (latestTurn) {
            const candidates = Array.from(
                latestTurn.querySelectorAll(
                    '[aria-label],[data-testid],[class]'
                )
            );

            for (const element of candidates) {
                const signature = [
                    element.getAttribute?.(
                        'aria-label'
                    ),
                    element.getAttribute?.(
                        'data-testid'
                    ),
                    typeof element.className === 'string'
                        ? element.className
                        : ''
                ]
                    .filter(Boolean)
                    .join(' ');

                if (
                    /analysis|thinking|reasoning|thought|思考|分析/i.test(
                        signature
                    )
                ) {
                    analysisLike.push({
                        tag: element.tagName,
                        aria_label: String(
                            element.getAttribute?.(
                                'aria-label'
                            )
                            || ''
                        ).slice(
                            0,
                            160
                        ),
                        data_testid: String(
                            element.getAttribute?.(
                                'data-testid'
                            )
                            || ''
                        ).slice(
                            0,
                            160
                        ),
                        class_sample: String(
                            typeof element.className === 'string'
                                ? element.className
                                : ''
                        ).slice(
                            0,
                            220
                        )
                    });

                    if (
                        analysisLike.length >= 10
                    ) {
                        break;
                    }
                }
            }
        }

        temporaryHighlight(
            latestTurn,
            '#5856d6',
            'Chappy Hub: 最新回答ターン'
        );

        temporaryHighlight(
            editor,
            '#ff9500',
            'Chappy Hub: 入力欄'
        );

        return {
            ok: true,
            href: location.href,
            title: document.title,
            completion,
            handoff_probe: handoffProbe,
            latest_turn: {
                found: !!latestTurn,
                source_mode: directTurns.length
                    ? 'data-virtualized-turn-content'
                    : (
                        classTurns.length
                            ? 'class-virtualized-turn'
                            : 'assistant-node-fallback'
                    ),
                candidate_turn_count: turns.length,
                assistant_marker_count: markerCount(
                    latestTurn
                ),
                text_length: latestText.length,
                rect: latestRect ? {
                    x: latestRect.x,
                    y: latestRect.y,
                    width: latestRect.width,
                    height: latestRect.height
                } : null,
                py_names_in_turn: uniqueNames(
                    latestText
                ).slice(
                    0,
                    12
                ),
                py_name_count_in_turn: uniqueNames(
                    latestText
                ).length,
                download_button_count: downloadButtons.length,
                download_button_names: downloadButtonNames.slice(
                    0,
                    12
                ),
                file_card_count: cardNames.length,
                file_card_names: cardNames.slice(
                    0,
                    12
                ),
                analysis_like_count: analysisLike.length,
                analysis_like_elements: analysisLike
            },
            recovery: {
                delivery_timeout: deliveryTimeout,
                connection_interrupted: connectionInterrupted,
                generation_error: generationError,
                retry_button: {
                    found: !!retryButton,
                    text: retryText,
                    aria_label: retryAriaLabel,
                    data_testid: retryTestId,
                    rect: retryRect ? {
                        x: retryRect.x,
                        y: retryRect.y,
                        width: retryRect.width,
                        height: retryRect.height
                    } : null,
                    nearby_text: retryContext
                },
                rate_limited: hasRateLimitText()
            },
            composer_lab: (() => { try { return composerLabSnapshot(bundle); } catch (_) { return {schema: 1, read_only: true, error: "diagnostic_failed"}; } })(),
            composer_inventory: (() => {
                const candidates = Array.from(document.querySelectorAll(
                    'textarea,input:not([type="hidden"]),[contenteditable],[role="textbox"]'
                ));
                return {
                    total: candidates.length,
                    visible_count: candidates.filter(visible).length,
                    existing_selector_count: bundle.candidates.length,
                    entries: candidates.slice(0, 40).map(el => ({
                        tag: el.tagName,
                        id: (el.id || '').slice(0, 100),
                        role: el.getAttribute('role'),
                        type: el.getAttribute('type'),
                        contenteditable: el.getAttribute('contenteditable'),
                        testid: el.getAttribute('data-testid'),
                        visible: visible(el),
                        excluded_area: isExcludedArea(el),
                        disabled: !!el.disabled || el.getAttribute('aria-disabled') === 'true',
                        readonly: !!el.readOnly,
                        rect: (() => {const r = el.getBoundingClientRect(); return {
                            x: Math.round(r.x), y: Math.round(r.y),
                            width: Math.round(r.width), height: Math.round(r.height)
                        };})()
                    })),
                    iframe_count: document.querySelectorAll('iframe').length,
                    viewport: {width: window.innerWidth, height: window.innerHeight}
                };
            })(),
            dom_counts: {
                body_text_length: domProbe.body_text_length,
                main_text_length: domProbe.main_text_length,
                main_count: domProbe.main_count,
                article_count: domProbe.article_count,
                virtualized_turn_count: messageDetection.virtualized_turns,
                user_group_count: messageDetection.user_groups,
                iframe_count: domProbe.iframe_count
            }
        };
    } catch (e) {
        return {
            ok: false,
            error: String(e)
        };
    }
})())
"""
        self.page.runJavaScript(
            js,
            lambda value: callback(
                self._as_dict(
                    value
                )
            ),
        )

    def inspect_recovery_debug(self, callback):
        js = self.JS_SELECTOR_HELPERS + r"""
JSON.stringify((() => {
    try {
        const timeout = detectDeliveryTimeoutMessage();
        const interrupted = detectConnectionInterruptedMessage();
        const generationError = detectGenerationError();
        const retry = findRetryButton();
        const bundle = findComposerBundle();
        const editor = bundle.editor;
        const snapshot = latestAssistantSnapshot();

        if (retry) {
            temporaryHighlight(retry, '#af52de', '再試行ボタン');
        }

        if (editor) {
            temporaryHighlight(editor, '#ff9500', '復旧用入力欄');
        }

        const retryRect = retry ? retry.getBoundingClientRect() : null;
        const editorRect = editor ? editor.getBoundingClientRect() : null;

        return {
            ok: true,
            delivery_timeout: timeout.present,
            delivery_timeout_text: timeout.text_sample,
            connection_interrupted: interrupted.present,
            connection_interrupted_text: interrupted.text_sample,
            retry_found: !!retry,
            retry_text: retry
                ? (
                    retry.getAttribute('aria-label')
                    || retry.innerText
                    || retry.textContent
                    || ''
                )
                : '',
            retry_aria_label: retry
                ? (
                    retry.getAttribute('aria-label')
                    || ''
                )
                : '',
            retry_testid: retry
                ? (
                    retry.getAttribute('data-testid')
                    || ''
                )
                : '',
            generation_error: generationError.present,
            generation_error_kind: generationError.kind,
            retry_available: generationError.retry_available,
            retry_rect: retryRect ? {
                x: retryRect.x,
                y: retryRect.y,
                width: retryRect.width,
                height: retryRect.height
            } : null,
            editor_found: !!editor,
            editor_ready: !!editor
                && !editor.disabled
                && editor.getAttribute('aria-disabled') !== 'true',
            editor_rect: editorRect ? {
                x: editorRect.x,
                y: editorRect.y,
                width: editorRect.width,
                height: editorRect.height
            } : null,
            viewport_width: window.innerWidth,
            viewport_height: window.innerHeight,
            user_message_count: userMessageCount(),
            assistant_message_count: snapshot.count,
            assistant_fingerprint: snapshot.fingerprint,
            generating: assistantLooksBusy()
        };

    } catch (error) {
        return {
            ok: false,
            error: String(error)
        };
    }
})())
"""
        self.page.runJavaScript(
            js,
            lambda value: callback(self._as_dict(value)),
        )

    def extract_handoff_prompt(
        self,
        callback,
    ):
        """
        Extract CHAPPY_NEXT with virtualized latest-turn ordering first.

        ChatGPT's virtualized DOM can expose assistant role nodes in an order
        that does not match conversation chronology. Prefer one-assistant
        virtualized turn wrappers sorted by their rendered document position.
        Fall back to roleMessageNodes only when no virtualized turn exists.
        """
        js = self.JS_SELECTOR_HELPERS + r"""
JSON.stringify((() => {
    try {
        const START = '<<<CHAPPY_NEXT>>>';
        const END = '<<<END_CHAPPY_NEXT>>>';
        const assistantMarkers = [
            'ChatGPT の発言:',
            'ChatGPT said:',
            'Assistant:'
        ];

        const textOf = element => String(
            element?.innerText
            || element?.textContent
            || ''
        );

        const markerCount = element => {
            const text = textOf(
                element
            );
            let count = 0;

            for (const marker of assistantMarkers) {
                let cursor = 0;

                while (true) {
                    const index = text.indexOf(
                        marker,
                        cursor
                    );

                    if (index < 0) {
                        break;
                    }

                    count++;
                    cursor = (
                        index
                        + marker.length
                    );
                }
            }

            return count;
        };

        const assistantTextFromTurn = turn => {
            const parsed = parseVirtualizedTurn(
                turn
            );

            if (
                parsed
                && parsed.assistant_text
            ) {
                return String(
                    parsed.assistant_text
                );
            }

            let text = textOf(
                turn
            );

            for (const marker of assistantMarkers) {
                const index = text.lastIndexOf(
                    marker
                );

                if (index >= 0) {
                    text = text.slice(
                        index + marker.length
                    );
                    break;
                }
            }

            return text.trim();
        };

        const extractBlock = text => {
            text = String(
                text
                || ''
            );

            const start = text.lastIndexOf(
                START
            );

            if (start < 0) {
                return {
                    found: false,
                    reason: 'start_marker_missing',
                    prompt: ''
                };
            }

            const bodyStart = (
                start
                + START.length
            );

            const end = text.indexOf(
                END,
                bodyStart
            );

            if (end < 0) {
                return {
                    found: false,
                    reason: 'end_marker_missing',
                    prompt: ''
                };
            }

            let prompt = text
                .slice(
                    bodyStart,
                    end
                )
                .trim();

            if (prompt.length > 12000) {
                prompt = prompt.slice(
                    0,
                    12000
                );
            }

            if (!prompt) {
                return {
                    found: false,
                    reason: 'empty_marker',
                    prompt: ''
                };
            }

            return {
                found: true,
                reason: 'complete',
                prompt
            };
        };

        const directTurns = Array.from(
            document.querySelectorAll(
                '[data-virtualized-turn-content]'
            )
        ).filter(
            turn => markerCount(
                turn
            ) === 1
        );

        const classTurns = Array.from(
            document.querySelectorAll(
                '[class*="data-virtualized-turn-content"]'
            )
        ).filter(
            turn => markerCount(
                turn
            ) === 1
        );

        const rawTurns = (
            directTurns.length
                ? directTurns
                : classTurns
        );

        // De-duplicate nested wrappers representing the same assistant turn.
        const uniqueTurns = [];

        for (const turn of rawTurns) {
            const nestedInExisting = uniqueTurns.some(
                existing => existing.contains(
                    turn
                )
            );

            if (nestedInExisting) {
                continue;
            }

            // Prefer the innermost single-assistant wrapper when the newly
            // found element contains an already collected one.
            for (
                let index = uniqueTurns.length - 1;
                index >= 0;
                index--
            ) {
                if (
                    turn.contains(
                        uniqueTurns[index]
                    )
                ) {
                    uniqueTurns.splice(
                        index,
                        1
                    );
                }
            }

            uniqueTurns.push(
                turn
            );
        }

        const orderedTurns = uniqueTurns
            .map(
                (turn, domIndex) => {
                    const rect = turn.getBoundingClientRect();

                    const documentY = (
                        Number.isFinite(
                            rect.top
                        )
                        ? (
                            rect.top
                            + (
                                window.scrollY
                                || document.documentElement.scrollTop
                                || 0
                            )
                        )
                        : Number.NaN
                    );

                    return {
                        turn,
                        domIndex,
                        documentY,
                        usableGeometry: (
                            Number.isFinite(
                                documentY
                            )
                            && rect.height > 0
                        )
                    };
                }
            )
            .sort(
                (a, b) => {
                    if (
                        a.usableGeometry
                        && b.usableGeometry
                        && a.documentY !== b.documentY
                    ) {
                        return (
                            a.documentY
                            - b.documentY
                        );
                    }

                    return (
                        a.domIndex
                        - b.domIndex
                    );
                }
            );

        if (orderedTurns.length) {
            const latestText = assistantTextFromTurn(
                orderedTurns[
                    orderedTurns.length - 1
                ].turn
            );

            const latestResult = extractBlock(
                latestText
            );

            if (latestResult.found) {
                return {
                    ok: true,
                    found: true,
                    prompt: latestResult.prompt,
                    prompt_length: latestResult.prompt.length,
                    assistant_length: latestText.length,
                    latest_assistant_length: latestText.length,
                    detection_mode: (
                        directTurns.length
                            ? 'latest-data-virtualized-turn'
                            : 'latest-class-virtualized-turn'
                    ),
                    source_offset: 0,
                    source: 'latest',
                    reason: 'found_latest',
                    candidate_turn_count: orderedTurns.length
                };
            }

            // Historical fallback remains allowed, but only after explicitly
            // checking the rendered latest assistant turn first.
            for (
                let index = orderedTurns.length - 2;
                index >= 0;
                index--
            ) {
                const text = assistantTextFromTurn(
                    orderedTurns[index].turn
                );
                const result = extractBlock(
                    text
                );

                if (!result.found) {
                    continue;
                }

                const sourceOffset = (
                    orderedTurns.length - 1 - index
                );

                return {
                    ok: true,
                    found: true,
                    prompt: result.prompt,
                    prompt_length: result.prompt.length,
                    assistant_length: text.length,
                    latest_assistant_length: latestText.length,
                    detection_mode: (
                        directTurns.length
                            ? 'history-data-virtualized-turn'
                            : 'history-class-virtualized-turn'
                    ),
                    source_offset: sourceOffset,
                    source: 'history',
                    reason: 'found_history_after_latest_check',
                    latest_reason: latestResult.reason,
                    candidate_turn_count: orderedTurns.length
                };
            }

            return {
                ok: true,
                found: false,
                prompt: '',
                prompt_length: 0,
                assistant_length: latestText.length,
                latest_assistant_length: latestText.length,
                detection_mode: (
                    directTurns.length
                        ? 'latest-data-virtualized-turn'
                        : 'latest-class-virtualized-turn'
                ),
                source_offset: null,
                source: 'none',
                reason: latestResult.reason,
                candidate_turn_count: orderedTurns.length
            };
        }

        // Legacy/fallback DOM only.
        const detection = roleMessageNodes(
            'assistant'
        );
        const messages = detection.nodes;

        if (!messages.length) {
            return {
                ok: true,
                found: false,
                prompt: '',
                prompt_length: 0,
                assistant_length: 0,
                latest_assistant_length: 0,
                detection_mode: detection.mode,
                source_offset: null,
                source: 'none',
                reason: 'assistant_not_found',
                candidate_turn_count: 0
            };
        }

        const assistantText = message => {
            let text = textOf(
                message
            );

            if (
                detection.mode
                === 'virtualized-turn-labels'
            ) {
                const parsed = parseVirtualizedTurn(
                    message
                );

                if (
                    parsed.assistant_text
                ) {
                    text = parsed.assistant_text;
                }
            }

            return String(
                text
                || ''
            );
        };

        const latestText = assistantText(
            messages[
                messages.length - 1
            ]
        );
        const latestResult = extractBlock(
            latestText
        );

        if (latestResult.found) {
            return {
                ok: true,
                found: true,
                prompt: latestResult.prompt,
                prompt_length: latestResult.prompt.length,
                assistant_length: latestText.length,
                latest_assistant_length: latestText.length,
                detection_mode: detection.mode,
                source_offset: 0,
                source: 'latest',
                reason: 'found_latest_legacy',
                candidate_turn_count: messages.length
            };
        }

        for (
            let index = messages.length - 2;
            index >= 0;
            index--
        ) {
            const text = assistantText(
                messages[index]
            );
            const result = extractBlock(
                text
            );

            if (!result.found) {
                continue;
            }

            const sourceOffset = (
                messages.length - 1 - index
            );

            return {
                ok: true,
                found: true,
                prompt: result.prompt,
                prompt_length: result.prompt.length,
                assistant_length: text.length,
                latest_assistant_length: latestText.length,
                detection_mode: detection.mode,
                source_offset: sourceOffset,
                source: 'history',
                reason: 'found_history_legacy',
                latest_reason: latestResult.reason,
                candidate_turn_count: messages.length
            };
        }

        return {
            ok: true,
            found: false,
            prompt: '',
            prompt_length: 0,
            assistant_length: latestText.length,
            latest_assistant_length: latestText.length,
            detection_mode: detection.mode,
            source_offset: null,
            source: 'none',
            reason: latestResult.reason,
            candidate_turn_count: messages.length
        };

    } catch (error) {
        return {
            ok: false,
            found: false,
            prompt: '',
            error: String(error)
        };
    }
})())
"""

        self.page.runJavaScript(
            js,
            lambda value: callback(
                self._as_dict(
                    value
                )
            ),
        )

    def send_recovery_prompt(self, text, callback):
        """Send recovery text even if the interrupted state still reports busy."""
        if not text.strip():
            callback({
                "ok": False,
                "error": "復旧用の送信文章が空です。",
            })
            return

        if self.native is None:
            callback({
                "ok": False,
                "error": "Windowsネイティブ入力を初期化できませんでした。",
            })
            return

        geometry_js = self.JS_SELECTOR_HELPERS + r"""
JSON.stringify((() => {
    try {
        const bundle = findComposerBundle();
        const editor = bundle.editor;
        const snapshot = latestAssistantSnapshot();

        if (!editor) {
            return {
                ok: false,
                error: '復旧用の入力欄を特定できません。'
            };
        }

        if (
            editor.disabled
            || editor.getAttribute('aria-disabled') === 'true'
        ) {
            return {
                ok: false,
                error: '復旧用の入力欄が無効です。'
            };
        }

        const rect = editor.getBoundingClientRect();

        temporaryHighlight(
            editor,
            '#ff9500',
            'Windowsが復旧文を入力'
        );

        return {
            ok: true,
            before_user_count: userMessageCount(),
            before_assistant_count: snapshot.count,
            before_assistant_fingerprint: snapshot.fingerprint,
            viewport_width: window.innerWidth,
            viewport_height: window.innerHeight,
            editor_rect: {
                x: rect.x,
                y: rect.y,
                width: rect.width,
                height: rect.height
            }
        };

    } catch (error) {
        return {
            ok: false,
            error: String(error)
        };
    }
})())
"""

        def got_geometry(value):
            result = self._as_dict(value)

            if not result.get("ok"):
                callback(result)
                return

            self._native_send_sequence(
                text=text,
                before_count=int(
                    result.get("before_user_count", 0)
                ),
                before_assistant_count=int(
                    result.get("before_assistant_count", 0)
                ),
                before_assistant_fingerprint=str(
                    result.get(
                        "before_assistant_fingerprint",
                        "none",
                    )
                ),
                viewport_width=float(
                    result.get("viewport_width", 1)
                ),
                viewport_height=float(
                    result.get("viewport_height", 1)
                ),
                editor_rect=result["editor_rect"],
                callback=callback,
            )

        self.page.runJavaScript(
            geometry_js,
            got_geometry,
        )

    def send_prompt(self, text, callback):
        if not text.strip():
            callback({
                "ok": False,
                "error": "送信する文章が空です。",
            })
            return

        if self.native is None:
            callback({
                "ok": False,
                "error": "Windowsネイティブ入力を初期化できませんでした。",
            })
            return

        geometry_js = self.JS_SELECTOR_HELPERS + r"""
JSON.stringify((() => {
    try {
        const bundle = findComposerBundle();
        const editor = bundle.editor;
        const snapshot = latestAssistantSnapshot();

        if (!editor) {
            return {
                ok: false,
                error: 'ChatGPTの入力欄を特定できません。'
            };
        }

        if (assistantLooksBusy()) {
            return {
                ok: false,
                error: 'ChatGPTがまだ回答中です。'
            };
        }

        const er = editor.getBoundingClientRect();

        temporaryHighlight(
            editor,
            '#ff3b30',
            'Windowsがここをクリックして入力'
        );

        return {
            ok: true,
            before_user_count: userMessageCount(),
            before_assistant_count: snapshot.count,
            before_assistant_fingerprint: snapshot.fingerprint,
            viewport_width: window.innerWidth,
            viewport_height: window.innerHeight,
            editor_rect: {
                x: er.x, y: er.y,
                width: er.width, height: er.height
            }
        };
    } catch (e) {
        return {
            ok: false,
            error: String(e)
        };
    }
})())
"""

        def got_geometry(value):
            result = self._as_dict(value)

            if not result.get("ok"):
                callback(result)
                return

            self._native_send_sequence(
                text=text,
                before_count=int(
                    result.get(
                        "before_user_count",
                        0,
                    )
                ),
                before_assistant_count=int(
                    result.get(
                        "before_assistant_count",
                        0,
                    )
                ),
                before_assistant_fingerprint=str(
                    result.get(
                        "before_assistant_fingerprint",
                        "none",
                    )
                ),
                viewport_width=float(
                    result.get(
                        "viewport_width",
                        1,
                    )
                ),
                viewport_height=float(
                    result.get(
                        "viewport_height",
                        1,
                    )
                ),
                editor_rect=result["editor_rect"],
                callback=callback,
            )

        self.page.runJavaScript(
            geometry_js,
            got_geometry,
        )

    def _screen_point_from_css(
        self,
        rect,
        viewport_width,
        viewport_height,
    ):
        view_size = self.web_view.size()

        sx = (
            view_size.width()
            / max(viewport_width, 1)
        )
        sy = (
            view_size.height()
            / max(viewport_height, 1)
        )

        css_x = (
            float(rect.get("x", 0))
            + float(rect.get("width", 0)) / 2
        )
        css_y = (
            float(rect.get("y", 0))
            + float(rect.get("height", 0)) / 2
        )

        local_x = int(css_x * sx)
        local_y = int(css_y * sy)

        global_point = self.web_view.mapToGlobal(
            QPoint(local_x, local_y)
        )

        return (
            global_point.x(),
            global_point.y(),
        )

    def native_move_to_css_rect(
        self,
        rect,
        viewport_width,
        viewport_height,
    ):
        """Move the real cursor to the center of a DOM rect."""
        if self.native is None:
            return {
                "ok": False,
                "error": "Windowsネイティブ入力を初期化できませんでした。",
            }

        try:
            if not self._activate_hub_window():
                return {
                    "ok": False,
                    "error": (
                        "Chappy Hubを前面ウィンドウとして確認できませんでした。"
                        "誤操作防止のためマウス操作を中止しました。"
                    ),
                }

            screen_x, screen_y = (
                self._screen_point_from_css(
                    rect,
                    viewport_width,
                    viewport_height,
                )
            )

            ok = self.native.move(
                screen_x,
                screen_y,
            )

            return {
                "ok": bool(ok),
                "screen_x": screen_x,
                "screen_y": screen_y,
            }

        except Exception as exc:
            return {
                "ok": False,
                "error": str(exc),
            }

    def native_click_css_rect(
        self,
        rect,
        viewport_width,
        viewport_height,
    ):
        """Click the center of a DOM rect using Windows SendInput."""
        if self.native is None:
            return {
                "ok": False,
                "error": "Windowsネイティブ入力を初期化できませんでした。",
            }

        try:
            if not self._activate_hub_window():
                return {
                    "ok": False,
                    "error": (
                        "Chappy Hubを前面ウィンドウとして確認できませんでした。"
                        "誤操作防止のためマウス操作を中止しました。"
                    ),
                }

            screen_x, screen_y = (
                self._screen_point_from_css(
                    rect,
                    viewport_width,
                    viewport_height,
                )
            )

            ok = self.native.click(
                screen_x,
                screen_y,
            )

            return {
                "ok": bool(ok),
                "screen_x": screen_x,
                "screen_y": screen_y,
            }

        except Exception as exc:
            return {
                "ok": False,
                "error": str(exc),
            }

    def _activate_hub_window(self):
        window = self.web_view.window()

        if not window.isVisible():
            return False

        was_maximized = window.isMaximized()

        if window.isMinimized():
            if was_maximized:
                window.showMaximized()
            else:
                window.showNormal()

        # Avoid repeatedly raising an already-active window. This reduces the
        # visible "double blur/flicker" during native automation.
        if not window.isActiveWindow():
            window.raise_()
            window.activateWindow()

        self.web_view.setFocus()

        if self.native is None:
            return False

        try:
            hwnd = int(window.winId())
            return bool(
                self.native.foreground_window(
                    hwnd
                )
            )
        except Exception:
            return False

    def _native_send_sequence(
        self,
        text,
        before_count,
        before_assistant_count,
        before_assistant_fingerprint,
        viewport_width,
        viewport_height,
        editor_rect,
        callback,
    ):
        if not self._activate_hub_window():
            callback({
                "ok": False,
                "error": (
                    "Chappy Hubを前面ウィンドウとして確認できませんでした。"
                    "別ウィンドウへの誤入力を防ぐため送信を中止しました。"
                ),
            })
            return

        editor_x, editor_y = (
            self._screen_point_from_css(
                editor_rect,
                viewport_width,
                viewport_height,
            )
        )

        QApplication.clipboard().setText(text)

        if not self.native.click(
            editor_x,
            editor_y,
        ):
            callback({
                "ok": False,
                "error": "Windowsの入力欄クリックに失敗しました。",
            })
            return

        QTimer.singleShot(
            120,
            lambda: self._native_select_all_and_paste(
                before_count,
                before_assistant_count,
                before_assistant_fingerprint,
                callback,
            ),
        )

    def _native_select_all_and_paste(
        self,
        before_count,
        before_assistant_count,
        before_assistant_fingerprint,
        callback,
    ):
        self.native.hotkey(
            self.native.VK_CONTROL,
            self.native.VK_A,
        )

        QTimer.singleShot(
            60,
            lambda: self.native.press_key(
                self.native.VK_BACK
            ),
        )

        QTimer.singleShot(
            130,
            lambda: self.native.hotkey(
                self.native.VK_CONTROL,
                self.native.VK_V,
            ),
        )

        QTimer.singleShot(
            650,
            lambda: self._verify_native_input(
                before_count,
                before_assistant_count,
                before_assistant_fingerprint,
                callback,
            ),
        )

    def _verify_native_input(
        self,
        before_count,
        before_assistant_count,
        before_assistant_fingerprint,
        callback,
    ):
        # Important:
        # 送信ボタンの位置は「貼り付け後」に取得する。
        # 入力によりComposerの高さやボタン配置が変わるため、
        # 入力前の座標を使うと別ボタンを押す危険がある。
        js = self.JS_SELECTOR_HELPERS + r"""
JSON.stringify((() => {
    try {
        const bundle = findComposerBundle();
        const editor = bundle.editor;
        const send = findSendButton(bundle);

        if (!editor || composerText(editor).length === 0) {
            return {
                ok: false,
                error: '入力内容を確認できません。'
            };
        }

        const sendRect = send
            ? send.getBoundingClientRect()
            : null;

        if (send) {
            temporaryHighlight(
                send,
                '#34c759',
                '貼り付け後に再検出した送信ボタン'
            );
        }

        return {
            ok: true,
            editor_text_length: composerText(editor).length,
            strict_send_found: !!send,
            send_enabled: !!send
                && !send.disabled
                && send.getAttribute('aria-disabled') !== 'true',
            viewport_width: window.innerWidth,
            viewport_height: window.innerHeight,
            send_rect: sendRect ? {
                x: sendRect.x,
                y: sendRect.y,
                width: sendRect.width,
                height: sendRect.height
            } : null
        };
    } catch (e) {
        return {
            ok: false,
            error: String(e)
        };
    }
})())
"""

        def after_verify(value):
            result = self._as_dict(value)

            if not result.get("ok"):
                callback({
                    "ok": False,
                    "error": (
                        "Windowsネイティブ入力で文字を入れられませんでした。"
                        "診断結果を送ってください。"
                    ),
                    "debug": result,
                })
                return

            # Mouse座標より安全なので、まずWindowsの本物のEnterキーで送る。
            self.native.press_key(
                self.native.VK_RETURN
            )

            QTimer.singleShot(
                750,
                lambda: self._verify_send_after_enter(
                    before_count,
                    before_assistant_count,
                    before_assistant_fingerprint,
                    callback,
                    result,
                ),
            )

        self.page.runJavaScript(
            js,
            after_verify,
        )

    def _verify_send_after_enter(
        self,
        before_count,
        before_assistant_count,
        before_assistant_fingerprint,
        callback,
        input_state,
    ):
        self._query_send_verification(
            before_count,
            before_assistant_count,
            before_assistant_fingerprint,
            lambda result: self._after_enter_verification(
                result,
                before_count,
                before_assistant_count,
                before_assistant_fingerprint,
                callback,
                input_state,
            ),
        )

    def _after_enter_verification(
        self,
        result,
        before_count,
        before_assistant_count,
        before_assistant_fingerprint,
        callback,
        input_state,
    ):
        if result.get("sent"):
            callback({
                "ok": True,
                "verified": True,
                "method": "windows-enter",
                "verification": result,
                "before_assistant_count": before_assistant_count,
                "before_assistant_fingerprint": before_assistant_fingerprint,
            })
            return

        # Enterで送れなかった場合のみ、
        # 「貼り付け後」に厳密判定した送信ボタンを再取得してクリック。
        self._click_fresh_strict_send_button(
            before_count,
            before_assistant_count,
            before_assistant_fingerprint,
            callback,
        )

    def _click_fresh_strict_send_button(
        self,
        before_count,
        before_assistant_count,
        before_assistant_fingerprint,
        callback,
        attempt=0,
    ):
        js = self.JS_SELECTOR_HELPERS + r"""
JSON.stringify((() => {
    try {
        const bundle = findComposerBundle();
        const send = findSendButton(bundle);

        if (!send) {
            return {
                ok: false,
                waitable: true,
                error: (
                    'ChatGPTの送信ボタンをまだ確認できません。'
                )
            };
        }

        if (
            send.disabled
            || send.getAttribute('aria-disabled') === 'true'
        ) {
            return {
                ok: false,
                waitable: true,
                error: '送信ボタンがまだ無効です。'
            };
        }

        const rect = send.getBoundingClientRect();

        temporaryHighlight(
            send,
            '#34c759',
            'Windowsがクリックする送信ボタン'
        );

        return {
            ok: true,
            viewport_width: window.innerWidth,
            viewport_height: window.innerHeight,
            send_rect: {
                x: rect.x,
                y: rect.y,
                width: rect.width,
                height: rect.height
            }
        };
    } catch (e) {
        return {
            ok: false,
            error: String(e)
        };
    }
})())
"""

        def got_button(value):
            result = self._as_dict(value)

            if not result.get("ok"):
                waitable = bool(
                    result.get(
                        "waitable",
                        False,
                    )
                )

                if (
                    waitable
                    and attempt < 5
                ):
                    next_attempt = (
                        attempt + 1
                    )

                    # The composer has already received the text. React/DOM
                    # state can take a moment to swap the microphone/disabled
                    # control into an enabled send button. Re-query the strict
                    # button instead of declaring failure or clicking a guess.
                    wait_ms = (
                        350
                        + next_attempt * 180
                    )

                    QTimer.singleShot(
                        wait_ms,
                        lambda: self._click_fresh_strict_send_button(
                            before_count,
                            before_assistant_count,
                            before_assistant_fingerprint,
                            callback,
                            attempt=next_attempt,
                        ),
                    )
                    return

                callback(result)
                return

            send_x, send_y = self._screen_point_from_css(
                result["send_rect"],
                float(result.get("viewport_width", 1)),
                float(result.get("viewport_height", 1)),
            )

            if not self.native.click(
                send_x,
                send_y,
            ):
                callback({
                    "ok": False,
                    "error": "Windowsの送信ボタンクリックに失敗しました。",
                })
                return

            QTimer.singleShot(
                750,
                lambda: self._verify_send_retry(
                    before_count,
                    before_assistant_count,
                    before_assistant_fingerprint,
                    callback,
                    attempt=0,
                ),
            )

        self.page.runJavaScript(
            js,
            got_button,
        )

    def _query_send_verification(
        self,
        before_count,
        before_assistant_count,
        before_assistant_fingerprint,
        callback,
    ):
        js = self.JS_SELECTOR_HELPERS + f"""
JSON.stringify((() => {{
    try {{
        const bundle = findComposerBundle();
        const editor = bundle.editor;
        const snapshot = latestAssistantSnapshot();

        const currentUserCount = userMessageCount();
        const composerLength = composerText(editor).length;

        const messageAdded = currentUserCount > {before_count};
        const assistantChanged = (
            snapshot.count > {before_assistant_count}
            || snapshot.fingerprint !== {before_assistant_fingerprint!r}
        );
        const generationStarted = assistantLooksBusy();
        const composerCleared = !!editor && composerLength === 0;

        return {{
            ok: true,
            sent: (
                messageAdded
                || generationStarted
                || composerCleared
                || assistantChanged
            ),
            message_added: messageAdded,
            generation_started: generationStarted,
            composer_cleared: composerCleared,
            assistant_changed: assistantChanged,
            current_user_count: currentUserCount,
            assistant_message_count: snapshot.count,
            assistant_fingerprint: snapshot.fingerprint,
            editor_text_length: composerLength
        }};
    }} catch (e) {{
        return {{
            ok: false,
            sent: false,
            error: String(e)
        }};
    }}
}})())
"""

        self.page.runJavaScript(
            js,
            lambda value: callback(
                self._as_dict(value)
            ),
        )

    def _verify_send_retry(
        self,
        before_count,
        before_assistant_count,
        before_assistant_fingerprint,
        callback,
        attempt=0,
    ):
        self._query_send_verification(
            before_count,
            before_assistant_count,
            before_assistant_fingerprint,
            lambda result: self._after_send_retry(
                result,
                before_count,
                before_assistant_count,
                before_assistant_fingerprint,
                callback,
                attempt,
            ),
        )

    def _after_send_retry(
        self,
        result,
        before_count,
        before_assistant_count,
        before_assistant_fingerprint,
        callback,
        attempt,
    ):
        if result.get("sent"):
            callback({
                "ok": True,
                "verified": True,
                "method": "windows-strict-button",
                "verification": result,
                "before_assistant_count": before_assistant_count,
                "before_assistant_fingerprint": before_assistant_fingerprint,
            })
            return

        if attempt < 7:
            QTimer.singleShot(
                300,
                lambda: self._verify_send_retry(
                    before_count,
                    before_assistant_count,
                    before_assistant_fingerprint,
                    callback,
                    attempt + 1,
                ),
            )
            return

        callback({
            "ok": False,
            "error": (
                "送信操作後もChatGPT側で送信開始を確認できませんでした。"
                "誤クリック防止のため、これ以上別のボタンは押しません。"
            ),
            "debug": result,
        })

    def recover_generation(
        self,
        callback,
        allow_stop=False,
    ):
        """
        ChatGPTの明示的な再試行/再生成ボタンをWindowsネイティブ入力で押す。
        無反応時だけ allow_stop=True で停止ボタン→再試行も許可する。
        """
        if self.native is None:
            callback({
                "ok": False,
                "error": "Windowsネイティブ入力を初期化できませんでした。",
            })
            return

        allow_stop_js = "true" if allow_stop else "false"

        js = self.JS_SELECTOR_HELPERS + f"""
JSON.stringify((() => {{
    try {{
        const retry = findRetryButton();

        if (retry) {{
            const rect = retry.getBoundingClientRect();

            temporaryHighlight(
                retry,
                '#ff9500',
                'Chappy Hub: 再試行'
            );

            return {{
                ok: true,
                action: 'retry',
                viewport_width: window.innerWidth,
                viewport_height: window.innerHeight,
                rect: {{
                    x: rect.x,
                    y: rect.y,
                    width: rect.width,
                    height: rect.height
                }}
            }};
        }}

        const stop = findStopButton();

        if ({allow_stop_js} && stop) {{
            const rect = stop.getBoundingClientRect();

            temporaryHighlight(
                stop,
                '#ff9500',
                'Chappy Hub: 無反応の生成を停止'
            );

            return {{
                ok: true,
                action: 'stop',
                viewport_width: window.innerWidth,
                viewport_height: window.innerHeight,
                rect: {{
                    x: rect.x,
                    y: rect.y,
                    width: rect.width,
                    height: rect.height
                }}
            }};
        }}

        return {{
            ok: false,
            error: (
                '再試行できるボタンを安全に特定できませんでした。'
            )
        }};
    }} catch (e) {{
        return {{
            ok: false,
            error: String(e)
        }};
    }}
}})())
"""

        def got_action(value):
            result = self._as_dict(value)

            if not result.get("ok"):
                callback(result)
                return

            x, y = self._screen_point_from_css(
                result["rect"],
                float(
                    result.get(
                        "viewport_width",
                        1,
                    )
                ),
                float(
                    result.get(
                        "viewport_height",
                        1,
                    )
                ),
            )

            if not self._activate_hub_window():
                callback({
                    "ok": False,
                    "error": (
                        "Chappy Hubを前面化できないため復旧クリックを中止しました。"
                    ),
                })
                return

            if not self.native.click(x, y):
                callback({
                    "ok": False,
                    "error": "Windowsネイティブクリックに失敗しました。",
                })
                return

            if result.get("action") == "retry":
                QTimer.singleShot(
                    700,
                    lambda: callback({
                        "ok": True,
                        "action": "retry",
                    }),
                )
                return

            # 無反応生成を停止した場合は、
            # ChatGPTが再試行/再生成ボタンを出すのを少し待つ。
            QTimer.singleShot(
                900,
                lambda: self._find_and_click_retry_after_stop(
                    callback,
                    attempt=0,
                ),
            )

        self.page.runJavaScript(
            js,
            got_action,
        )

    def _find_and_click_retry_after_stop(
        self,
        callback,
        attempt=0,
    ):
        js = self.JS_SELECTOR_HELPERS + r"""
JSON.stringify((() => {
    try {
        const retry = findRetryButton();

        if (!retry) {
            return {
                ok: false,
                found: false
            };
        }

        const rect = retry.getBoundingClientRect();

        temporaryHighlight(
            retry,
            '#ff9500',
            'Chappy Hub: 停止後の再試行'
        );

        return {
            ok: true,
            found: true,
            viewport_width: window.innerWidth,
            viewport_height: window.innerHeight,
            rect: {
                x: rect.x,
                y: rect.y,
                width: rect.width,
                height: rect.height
            }
        };
    } catch (e) {
        return {
            ok: false,
            found: false,
            error: String(e)
        };
    }
})())
"""

        def got_retry(value):
            result = self._as_dict(value)

            if result.get("found"):
                x, y = self._screen_point_from_css(
                    result["rect"],
                    float(result.get("viewport_width", 1)),
                    float(result.get("viewport_height", 1)),
                )

                if not self._activate_hub_window():
                    callback({
                        "ok": False,
                        "error": (
                            "Chappy Hubを前面化できないため再試行クリックを中止しました。"
                        ),
                    })
                    return

                if not self.native.click(x, y):
                    callback({
                        "ok": False,
                        "error": "停止後の再試行クリックに失敗しました。",
                    })
                    return

                QTimer.singleShot(
                    700,
                    lambda: callback({
                        "ok": True,
                        "action": "stop-then-retry",
                    }),
                )
                return

            if attempt < 5:
                QTimer.singleShot(
                    500,
                    lambda: self._find_and_click_retry_after_stop(
                        callback,
                        attempt + 1,
                    ),
                )
                return

            callback({
                "ok": False,
                "error": (
                    "無反応の生成は停止しましたが、"
                    "再試行/再生成ボタンを確認できませんでした。"
                ),
            })

        self.page.runJavaScript(
            js,
            got_retry,
        )

    @staticmethod
    def _as_dict(value):
        if isinstance(value, dict):
            return value

        if isinstance(value, str):
            if not value:
                return {
                    "ok": False,
                    "error": (
                        "ChatGPT画面からJavaScript結果を受け取れませんでした。"
                        "（空の結果）"
                    ),
                }

            try:
                parsed = json.loads(value)
            except json.JSONDecodeError as exc:
                return {
                    "ok": False,
                    "error": (
                        "JavaScript結果のJSON解析に失敗しました。 "
                        f"error={exc}; result={value[:300]!r}"
                    ),
                }

            if isinstance(parsed, dict):
                return parsed

            return {
                "ok": False,
                "error": (
                    "JavaScriptのJSON結果が辞書形式ではありません。 "
                    f"result={parsed!r}"
                ),
            }

        return {
            "ok": False,
            "error": (
                "JavaScript結果を取得できませんでした。 "
                f"result={value!r}"
            ),
        }
