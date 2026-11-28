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
            legacy_score: legacy ? legacy.score : null, excluded,
            ancestor_tags: (() => {const tags=[];let n=el;while(n&&tags.length<8){tags.push(n.tagName);n=n.parentElement;}return tags;})(),
            methods: flags};
    });
    const methods = Object.keys({A_legacy:0,B_attributes:0,C_geometry:0,D_structure:0,E_focus:0,F_agreement:0,G_excluded:0,H_editable_visible:0});
    return {schema: 1, read_only: true, total: nodes.length, sampled: rows.length,
        truncated: nodes.length > rows.length,
        viewport:{width:window.innerWidth,height:window.innerHeight},
        focus_observed: rows.some(row => row.methods.E_focus),
        methods: Object.fromEntries(methods.map(name => [name, rows.filter(row => row.methods[name]).map(row => row.candidate)])),
        candidates: rows, elapsed_ms: Math.round((performance.now()-started)*100)/100};
}
"""
