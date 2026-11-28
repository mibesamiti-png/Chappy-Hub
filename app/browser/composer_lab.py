"""Read-only Composer Lab diagnostic; never used by send or recovery paths."""

COMPOSER_LAB_JS = r"""
function composerLabSnapshot(bundle) {
    // Read-only diagnostic inventory. No input, focus, click, or DOM mutation.
    const started = performance.now();
    const rules = ['[role="dialog"]','[aria-modal="true"]','nav','aside','header',
        '[data-testid*="sidebar"]','[class*="sidebar"]','[data-testid*="search"]','[role="search"]'];
    const nodes = Array.from(document.querySelectorAll('textarea,input,[contenteditable],[role="textbox"]'));
    const rows = nodes.slice(0, 40).map((el, i) => {
        const attr = name => el.getAttribute(name);
        const rect = el.getBoundingClientRect();
        const shown = visible(el);
        const editable = el.tagName === 'TEXTAREA' || el.isContentEditable ||
            (el.tagName === 'INPUT' && ['text','search','email','url','tel','password','number'].includes(el.type));
        const usable = shown && editable && !el.disabled && !el.readOnly &&
            attr('aria-disabled') !== 'true' && attr('aria-readonly') !== 'true' && !el.closest('[inert]');
        const excluded = rules.flatMap(rule => {
            const ancestor = el.closest(rule);
            if (!ancestor) return [];
            let depth = 0, node = el;
            while (node && node !== ancestor) { node = node.parentElement; depth++; }
            return [{rule, depth, tag: ancestor.tagName}];
        });
        // Compare explanations, not alternate production selectors. A MAIN
        // class substring can describe a layout, not a sidebar control.
        const exclusionAudit = {
            legacy_hit: excluded.length > 0,
            layout_main_hits: excluded.filter(hit => hit.rule === '[class*="sidebar"]' && hit.tag === 'MAIN'),
            other_hits: excluded.filter(hit => !(hit.rule === '[class*="sidebar"]' && hit.tag === 'MAIN')),
            semantic_regions: [],
            layout_and_region_overlap: false
        };
        // Walk all ancestors: closest() alone can conceal a second matching
        // ancestor, e.g. a nested sidebar within a MAIN layout.
        for (let n = el, depth = 0; n; n = n.parentElement, depth++) {
            const role = n.getAttribute('role');
            const tag = n.tagName;
            const region = ['NAV','ASIDE','HEADER'].includes(tag) ||
                ['dialog','search','navigation','complementary','banner'].includes(role) ||
                n.getAttribute('aria-modal') === 'true';
            if (region) exclusionAudit.semantic_regions.push({tag, role, depth});
        }
        exclusionAudit.layout_and_region_overlap =
            exclusionAudit.layout_main_hits.length > 0 && exclusionAudit.semantic_regions.length > 0;
        exclusionAudit.classification = !excluded.length ? 'no_legacy_hit' :
            exclusionAudit.other_hits.length || exclusionAudit.semantic_regions.length ? 'region_or_other_rule' :
            exclusionAudit.layout_main_hits.length ? 'main_layout_substring_only' : 'unclassified';
        const legacy = bundle.candidates.find(c => c.element === el);
        const active = document.activeElement;
        const focus = active === el || (!!active && el.contains(active));
        const flags = {
            A_legacy: bundle.editor === el,
            B_attributes: usable && (attr('role') === 'textbox' || el.tagName === 'TEXTAREA' || el.isContentEditable),
            C_geometry: usable && rect.width >= 200 && rect.top >= 0 && rect.bottom <= window.innerHeight && rect.left >= 0 && rect.right <= window.innerWidth,
            D_structure: usable && !!el.closest('form'),
            E_focus: usable && focus,
            G_excluded: excluded.length > 0,
            H_editable_visible: usable
        };
        flags.F_agreement = flags.B_attributes && flags.C_geometry && flags.D_structure;
        return {candidate: i + 1, tag: el.tagName, role: attr('role'),
            input_type: el.tagName === 'INPUT' ? el.type : null,
            rect: {x: Math.round(rect.x),y: Math.round(rect.y),width: Math.round(rect.width),height: Math.round(rect.height)},
            visible: shown, editable: !!editable, disabled: !!el.disabled,
            readonly: !!el.readOnly || attr('aria-readonly') === 'true',
            legacy_score: legacy ? legacy.score : null, excluded, exclusion_audit: exclusionAudit,
            ancestor_tags: (() => {const tags=[];let n=el;while(n&&tags.length<8){tags.push(n.tagName);n=n.parentElement;}return tags;})(),
            methods: flags};
    });
    const methods = Object.keys({A_legacy:0,B_attributes:0,C_geometry:0,D_structure:0,E_focus:0,F_agreement:0,G_excluded:0,H_editable_visible:0});
    return {schema: 2, read_only: true, total: nodes.length, sampled: rows.length,
        truncated: nodes.length > rows.length,
        viewport:{width:window.innerWidth,height:window.innerHeight},
        focus_observed: rows.some(row => row.methods.E_focus),
        methods: Object.fromEntries(methods.map(name => [name, rows.filter(row => row.methods[name]).map(row => row.candidate)])),
        candidates: rows, elapsed_ms: Math.round((performance.now()-started)*100)/100};
}
"""

# Session-local, explicit manual captures only. Retain no page content or URL.
from collections import deque
from urllib.parse import urlsplit

_METHODS = ("A_legacy", "B_attributes", "C_geometry", "D_structure",
            "E_focus", "F_agreement", "G_excluded", "H_editable_visible")
_CLASSES = ("no_legacy_hit", "region_or_other_rule",
            "main_layout_substring_only", "unclassified")


def _obj(value):
    return value if isinstance(value, dict) else {}


def _count(value):
    return value if type(value) is int and 0 <= value <= 1000000 else None



# Labels are user-declared test conditions, never automatically inferred.
CAPTURE_LABELS = (
    ("unspecified", "状態ラベルなし"),
    ("existing_empty", "既存チャット・入力欄が空"),
    ("existing_typed", "既存チャット・文字入力済み"),
    ("sidebar_closed", "サイドバーを閉じた状態"),
    ("sidebar_open", "サイドバーを開いた状態"),
    ("new_chat", "新規チャット"),
    ("generating", "回答中"),
    ("completed", "回答完了後"),
    ("attachment", "ファイル添付状態"),
)

class ComposerLabHistory:
    """Bounded in-memory comparison; no automatic capture or persistence."""

    def __init__(self):
        self._rows = deque(maxlen=8)
        self._sequence = 0

    def capture(self, report, label="unspecified"):
        report = _obj(report)
        lab = _obj(report.get("composer_lab"))
        if report.get("ok") is not True or lab.get("schema") != 2 or lab.get("read_only") is not True:
            return self.snapshot()
        if lab.get("error") or not isinstance(lab.get("candidates"), list):
            return self.snapshot()

        completion = _obj(report.get("completion"))
        try:
            url = urlsplit(report.get("href", ""))
            if url.scheme == "https" and url.hostname == "chatgpt.com":
                page_kind = "existing_chat" if url.path.startswith("/c/") else (
                    "home_or_new_chat" if url.path == "/" else "other")
            else:
                page_kind = "other"
        except (ValueError, TypeError, AttributeError):
            page_kind = "unknown"

        methods = _obj(lab.get("methods"))
        counts = {name: len(methods[name]) if isinstance(methods.get(name), list)
                  else None for name in _METHODS}
        candidates = []
        for row in lab["candidates"][:40]:
            row = _obj(row)
            if _obj(row.get("methods")).get("H_editable_visible") is not True:
                continue
            audit = _obj(row.get("exclusion_audit"))
            classification = audit.get("classification")
            rect = _obj(row.get("rect"))
            candidates.append({
                "candidate": _count(row.get("candidate")),
                "classification": classification if classification in _CLASSES else "unclassified",
                "rect": {key: _count(rect.get(key)) for key in ("x", "y", "width", "height")},
            })

        viewport = _obj(lab.get("viewport"))
        self._sequence += 1
        self._rows.append({
            "capture": self._sequence,
            "user_label": label if isinstance(label, str) and label in dict(CAPTURE_LABELS) else "unspecified",
            "page_kind": page_kind,
            "generating": completion.get("generating") is True,
            "legacy_editor_found": completion.get("editor_found") is True,
            "focus_observed": lab.get("focus_observed") is True,
            "truncated": lab.get("truncated") is True,
            "viewport": {key: _count(viewport.get(key)) for key in ("width", "height")},
            "method_counts": counts,
            "visible_editable": candidates,
        })
        return self.snapshot()

    def snapshot(self):
        # Fresh copies: caller edits cannot change stored captures.
        import copy
        return {"schema": 1, "scope": "manual_session_only", "limit": 8,
                "captures": copy.deepcopy(list(self._rows))}
