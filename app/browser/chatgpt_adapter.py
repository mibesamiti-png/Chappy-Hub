import ctypes
import json
import sys
from ctypes import wintypes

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
        try:
            self.user32.ShowWindow(hwnd, 5)
            self.user32.SetForegroundWindow(hwnd)
        except Exception:
            pass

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
            'main, [role="main"], [data-message-author-role="assistant"]'
        );

        if (inMain) return button;
    }

    return null;
}

function detectGenerationError() {
    const messages = Array.from(
        document.querySelectorAll(
            '[data-message-author-role="assistant"]'
        )
    );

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
            '[data-message-author-role="assistant"], main, [role="main"]'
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

function userMessageCount() {
    return document.querySelectorAll(
        '[data-message-author-role="user"]'
    ).length;
}

function assistantMessageCount() {
    return document.querySelectorAll(
        '[data-message-author-role="assistant"]'
    ).length;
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
    const messages = Array.from(
        document.querySelectorAll(
            '[data-message-author-role="assistant"]'
        )
    );

    if (!messages.length) {
        return {
            count: 0,
            length: 0,
            fingerprint: 'none'
        };
    }

    const last = messages[messages.length - 1];
    const text = (
        last.innerText
        || last.textContent
        || ''
    )
        .replace(/\s+/g, ' ')
        .trim();

    // 本文そのものはPython側へ返さない。
    // 変化検知に必要なfingerprintだけ返す。
    const structural = [
        text,
        String(last.innerHTML?.length || 0),
        String(last.querySelectorAll('*').length)
    ].join('|');

    return {
        count: messages.length,
        length: text.length,
        fingerprint: hashString(structural)
    };
}

function assistantLooksBusy() {
    if (findStopButton()) return true;

    const messages = Array.from(
        document.querySelectorAll(
            '[data-message-author-role="assistant"]'
        )
    );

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
            href: location.href,
            user_message_count: userMessageCount(),
            assistant_message_count: snapshot.count,
            assistant_length: snapshot.length,
            assistant_fingerprint: snapshot.fingerprint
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
        js = self.JS_SELECTOR_HELPERS + r"""
JSON.stringify((() => {
    try {
        const bundle = findComposerBundle();
        const editor = bundle.editor;
        const root = bundle.root;
        const send = findSendButton(bundle);
        const stop = findStopButton();

        temporaryHighlight(
            editor,
            '#ff3b30',
            'Chappy Hub: 入力欄'
        );

        temporaryHighlight(
            send,
            '#34c759',
            'Chappy Hub: 送信ボタン'
        );

        const er = editor ? editor.getBoundingClientRect() : null;
        const sr = send ? send.getBoundingClientRect() : null;

        return {
            ok: true,
            href: location.href,
            title: document.title,
            viewport: {
                width: window.innerWidth,
                height: window.innerHeight,
                devicePixelRatio: window.devicePixelRatio
            },
            editor_score: bundle.score,
            editor: elementInfo(editor),
            composer_root: elementInfo(root),
            send_button: elementInfo(send),
            stop_button: elementInfo(stop),
            editor_rect: er ? {
                x: er.x, y: er.y,
                width: er.width, height: er.height
            } : null,
            send_rect: sr ? {
                x: sr.x, y: sr.y,
                width: sr.width, height: sr.height
            } : null,
            user_message_count: userMessageCount(),
            assistant_snapshot: latestAssistantSnapshot(),
            generating: assistantLooksBusy(),
            generation_error: detectGenerationError(),
            rate_limited: hasRateLimitText()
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

    def _activate_hub_window(self):
        window = self.web_view.window()
        window.showNormal()
        window.raise_()
        window.activateWindow()
        self.web_view.setFocus()

        try:
            hwnd = int(window.winId())
            self.native.foreground_window(hwnd)
        except Exception:
            pass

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
        self._activate_hub_window()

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
    ):
        js = self.JS_SELECTOR_HELPERS + r"""
JSON.stringify((() => {
    try {
        const bundle = findComposerBundle();
        const send = findSendButton(bundle);

        if (!send) {
            return {
                ok: false,
                error: (
                    '誤クリック防止のため停止しました。'
                    + ' ChatGPTの送信ボタンだと確実に判断できる'
                    + ' data-testid / aria-label が見つかりません。'
                )
            };
        }

        if (
            send.disabled
            || send.getAttribute('aria-disabled') === 'true'
        ) {
            return {
                ok: false,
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

            self._activate_hub_window()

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

                self._activate_hub_window()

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
