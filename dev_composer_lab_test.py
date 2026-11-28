import ast
import pathlib
import subprocess
import unittest

ROOT = pathlib.Path(__file__).resolve().parent

class ComposerLabTests(unittest.TestCase):
    def test_fixture(self):
        from app.browser.composer_lab import COMPOSER_LAB_JS
        fixture = r"""
const assert = require('node:assert/strict');
const window = {innerWidth: 1000, innerHeight: 800};
const performance = {now: () => 0};
function node(tag, attrs={}, parent=null, shown=true, editable=false) {
    return {tagName:tag, parentElement:parent, type:attrs.type||'text',
        isContentEditable:editable, disabled:false, readOnly:false,
        get value(){throw Error('value read');}, get textContent(){throw Error('text read');},
        get innerHTML(){throw Error('html read');},
        getAttribute:k=>attrs[k]??null,
        getBoundingClientRect:()=>({x:300,y:700,left:300,right:700,top:700,bottom:740,width:400,height:40}),
        shown, closest(rule){for(let n=this;n;n=n.parentElement){if(rule==='form'&&n.tagName==='FORM')return n;if(rule==='[class*="sidebar"]'&&n.getAttribute('class')==='sidebar-layout')return n;if(rule==='nav'&&n.tagName==='NAV')return n;if(rule==='[role="dialog"]'&&n.getAttribute('role')==='dialog')return n;}return null;},
        contains(n){return n===this;}};
}
function visible(el){return el.shown;}
const outer=node('DIV',{class:'sidebar-layout'}), form=node('FORM',{},outer);
const editor=node('DIV',{role:'textbox'},form,true,true);
const file=node('INPUT',{type:'file'},null,false);
const search=node('INPUT',{type:'search'},node('NAV'),true);
const modal=node('TEXTAREA',{},node('DIV',{role:'dialog'}),true);
modal.readOnly=true;
const document={activeElement:editor,querySelectorAll:()=>[file,editor,search,modal]};
const bundle={editor:null,candidates:[{element:editor,score:-99999}]};
"""
        checks = r"""
const r=composerLabSnapshot(bundle);
assert.equal(r.total,4);
assert.deepEqual(r.methods.A_legacy,[]);
assert.deepEqual(r.methods.B_attributes,[2]);
assert.deepEqual(r.methods.E_focus,[2]);
assert.deepEqual(r.methods.F_agreement,[2]);
assert.deepEqual(r.methods.G_excluded,[2,3,4]);
assert.deepEqual(r.methods.H_editable_visible,[2,3]);
assert.equal(r.candidates[1].excluded[0].rule,'[class*="sidebar"]');
assert.equal(r.candidates[1].excluded[0].depth,2);
assert.equal(r.candidates[1].legacy_score,-99999);
document.querySelectorAll=()=>Array.from({length:42},()=>file);
const capped=composerLabSnapshot(bundle);
assert.equal(capped.sampled,40);assert.equal(capped.truncated,true);
// Reproduce the actual measured 51-level MAIN ancestor.
const layout=node('MAIN',{class:'sidebar-layout'});
let parent=layout;
for(let i=0;i<50;i++) parent=node(i===0?'FORM':'DIV',{},parent);
const deep=node('DIV',{role:'textbox'},parent,true,true);
const nav=node('NAV',{},layout);
const sidebar=node('DIV',{class:'sidebar-layout'},nav);
const sideEditor=node('DIV',{role:'textbox'},sidebar,true,true);
const searchRegion=node('DIV',{role:'search'},layout);
const searchBox=node('INPUT',{type:'search'},searchRegion,true);
const dialog=node('DIV',{role:'dialog'},layout);
const modalBox=node('TEXTAREA',{},dialog,true);
const hiddenBox=node('DIV',{role:'textbox'},parent,false,true);
const disabledBox=node('DIV',{role:'textbox'},parent,true,true);
disabledBox.disabled=true;
document.querySelectorAll=()=>[deep,sideEditor,searchBox,modalBox,hiddenBox,disabledBox];
document.activeElement=deep;
const audit=composerLabSnapshot({editor:null,candidates:[{element:deep,score:-99999}]});
assert.equal(audit.schema,2);
assert.equal(audit.candidates[0].excluded[0].depth,51);
assert.equal(audit.candidates[0].exclusion_audit.classification,'main_layout_substring_only');
for(const i of [1,2,3]) assert.equal(audit.candidates[i].exclusion_audit.classification,'region_or_other_rule');
assert.equal(audit.candidates[1].exclusion_audit.semantic_regions[0].tag,'NAV');
assert.equal(audit.candidates[2].exclusion_audit.layout_and_region_overlap,true);
assert.equal(audit.candidates[4].methods.H_editable_visible,false);
assert.equal(audit.candidates[5].methods.H_editable_visible,false);
assert.equal(audit.candidates[0].legacy_score,-99999);

// Reproduce measured DIV layout depth and geometry variations independently
// of the live site. These are diagnostic fixtures, not interaction targets.
const divLayout=node('DIV',{class:'sidebar-layout'});
let divParent=divLayout;
for(let i=0;i<56;i++) divParent=node(i===0?'FORM':'DIV',{},divParent);
const visibleEditor=node('DIV',{role:'textbox'},divParent,true,true);
const hiddenEditor=node('DIV',{role:'textbox'},divParent,false,true);
document.querySelectorAll=()=>[file,hiddenEditor,visibleEditor];
for(const [x,y,w,h] of [[280,700,400,36],[280,380,400,26],[240,650,500,26]]) {
    visibleEditor.getBoundingClientRect=()=>({x,y,left:x,right:x+w,top:y,bottom:y+h,width:w,height:h});
    document.activeElement=null;
    const result=composerLabSnapshot({editor:null,candidates:[{element:visibleEditor,score:-99999}]});
    assert.deepEqual(result.methods.F_agreement,[3]);
    assert.deepEqual(result.methods.E_focus,[]);
    assert.equal(result.candidates[2].excluded[0].depth,57);
    assert.equal(result.candidates[2].excluded[0].tag,'DIV');
    assert.equal(result.candidates[2].exclusion_audit.classification,'region_or_other_rule');
    assert.deepEqual(result.candidates[2].rect,{x,y,width:w,height:h});
}
console.log('Composer Lab synthetic checks passed');
"""
        subprocess.run(["node","-e", fixture+COMPOSER_LAB_JS+checks],check=True)
    def test_manual_history(self):
        from app.browser.composer_lab import ComposerLabHistory
        h = ComposerLabHistory()
        report = {"ok": True, "href": "https://chatgpt.com/c/secret", "title": "secret",
                  "completion": {"generating": False, "editor_found": False},
                  "composer_lab": {"schema": 2, "read_only": True, "focus_observed": True,
                    "methods": {"H_editable_visible": [6]}, "candidates": [{
                        "candidate": 6, "methods": {"H_editable_visible": True},
                        "exclusion_audit": {"classification": "main_layout_substring_only"},
                        "rect": {"x": 580, "y": 920, "width": 550, "height": 36},
                        "text": "secret"}]}}
        first = h.capture(report)
        self.assertEqual(first["captures"][0]["page_kind"], "existing_chat")
        self.assertEqual(first["captures"][0]["visible_editable"][0]["candidate"], 6)
        self.assertNotIn("secret", repr(first))
        first["captures"][0]["page_kind"] = "tampered"
        self.assertEqual(h.snapshot()["captures"][0]["page_kind"], "existing_chat")
        self.assertEqual(h.capture({"ok": False}), h.snapshot())
        report["href"] = "https://chatgpt.com/"
        report["completion"]["generating"] = True
        for _ in range(10):
            h.capture(report)
        history = h.snapshot()["captures"]
        self.assertEqual(len(history), 8)
        self.assertEqual(history[0]["capture"], 4)
        self.assertEqual(history[-1]["capture"], 11)
        self.assertEqual(history[-1]["page_kind"], "home_or_new_chat")
        self.assertTrue(history[-1]["generating"])
        self.assertEqual(ComposerLabHistory().snapshot()["captures"], [])

    def test_capture_labels(self):
        from app.browser.composer_lab import ComposerLabHistory, CAPTURE_LABELS
        h = ComposerLabHistory()
        report = {"ok": True, "composer_lab": {"schema": 2, "read_only": True,
                   "candidates": []}}
        for key, _ in CAPTURE_LABELS:
            h.capture(report, key)
        self.assertEqual([r["user_label"] for r in h.snapshot()["captures"]],
                         [key for key, _ in CAPTURE_LABELS][1:])
        h.capture(report, "private arbitrary text")
        self.assertEqual(h.snapshot()["captures"][-1]["user_label"], "unspecified")
        h.capture(report, ["attachment"])
        self.assertEqual(h.snapshot()["captures"][-1]["user_label"], "unspecified")

    def test_observed_metadata_replay(self):
        import json
        from app.browser.composer_lab import ComposerLabHistory
        fixture = json.loads((ROOT / "tests/fixtures/composer_lab_observations.json").read_text(encoding="utf-8"))
        samples = fixture["samples"]
        self.assertEqual(len(samples), 13)
        self.assertEqual(sum(s["method_counts"]["E_focus"] for s in samples), 12)
        self.assertEqual(sum(s["method_counts"]["F_agreement"] for s in samples), 13)
        self.assertEqual(sum(s["method_counts"]["A_legacy"] for s in samples), 0)
        self.assertEqual({s["user_label"] for s in samples if s["release"] == "0.13.5"},
                         {"existing_empty", "existing_typed", "attachment"})
        histories = {}
        for s in samples:
            history = histories.setdefault(s["release"], ComposerLabHistory())
            # Replay aggregate counts only, not original DOM or input.
            report = {"ok": True,
                      "href": "https://chatgpt.com/" if s["page_kind"] == "home_or_new_chat" else "https://chatgpt.com/c/synthetic",
                      "completion": {"generating": s["generating"], "editor_found": False},
                      "composer_lab": {"schema": 2, "read_only": True, "focus_observed": s["focus_observed"],
                        "methods": {k: list(range(v)) for k, v in s["method_counts"].items()},
                        "candidates": [{"candidate": s["candidate"],
                          "methods": {"H_editable_visible": True},
                          "exclusion_audit": {"classification": s["classification"]},
                          "rect": s["rect"]}]}}
            row = history.capture(report, s["user_label"])["captures"][-1]
            for key in ("capture", "page_kind", "generating", "focus_observed", "method_counts", "user_label"):
                self.assertEqual(row[key], s[key])
            self.assertEqual(row["visible_editable"][0]["rect"], s["rect"])

    def test_diagnostic_only(self):
        tree=ast.parse((ROOT/"app/browser/chatgpt_adapter.py").read_text(encoding="utf-8"))
        cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=="ChatGPTAdapter")
        users=[n.name for n in cls.body if isinstance(n,ast.FunctionDef) and any(isinstance(x,ast.Name) and x.id=="COMPOSER_LAB_JS" for x in ast.walk(n))]
        self.assertEqual(users,["diagnose"])

if __name__=="__main__":
    unittest.main()
