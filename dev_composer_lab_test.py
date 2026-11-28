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
console.log('Composer Lab synthetic checks passed');
"""
        subprocess.run(["node","-e", fixture+COMPOSER_LAB_JS+checks],check=True)
    def test_diagnostic_only(self):
        tree=ast.parse((ROOT/"app/browser/chatgpt_adapter.py").read_text(encoding="utf-8"))
        cls=next(n for n in tree.body if isinstance(n,ast.ClassDef) and n.name=="ChatGPTAdapter")
        users=[n.name for n in cls.body if isinstance(n,ast.FunctionDef) and any(isinstance(x,ast.Name) and x.id=="COMPOSER_LAB_JS" for x in ast.walk(n))]
        self.assertEqual(users,["diagnose"])

if __name__=="__main__":
    unittest.main()
