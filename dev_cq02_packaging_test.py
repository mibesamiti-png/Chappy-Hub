"""Test delivered v2 bundle without optional source files; never start v2."""
import ast
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile
from build_integrated_package import build
from app import integrated_update

ROOT=Path(__file__).resolve().parent


class Packaging(unittest.TestCase):
    def test_existing_allowlist_and_explicit_lazy_bundle(self):
        from scripts.bundle_hlt import NAMES,block,START,END
        raw=(ROOT/"app/integrated_ui.py").read_text(encoding="utf-8")
        self.assertEqual(raw[raw.index(START):raw.index(END)+len(END)],block())
        self.assertIn("app/integrated_ui.py",integrated_update.UPDATE_FILES)
        for name in NAMES.values():
            self.assertNotIn(name,integrated_update.UPDATE_FILES)
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);archive=root/"candidate.zip";build(archive)
            dest=root/"installed"
            with zipfile.ZipFile(archive) as z:z.extractall(dest)
            # Simulate existing updater target without standalone HLT files.
            for name in NAMES.values():(dest/name).unlink(missing_ok=True)
            script=r"""
import ast,sys,hashlib
from pathlib import Path
sys.path.insert(0,sys.argv[1])
import app
root=Path(sys.argv[1])
raw=(root/'app/integrated_ui.py').read_text(encoding='utf-8')
tree=ast.parse(raw)
selected=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name in ('hlt_modules','hlt_v2_modules')
          or isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='HLT_SOURCES' for t in n.targets)]
ns={}
exec(compile(ast.Module(body=selected,type_ignores=[]),'<delivered GUI>','exec'),ns)
assert 'app.hlt_v2_codec' not in sys.modules
old=ns['hlt_modules']()
assert 'app.hlt_v2_codec' not in sys.modules
assert set(old)=={'local','desktop'}
# Explicit load, no provider or authority activation.
new=ns['hlt_v2_modules']()
assert new['v2_codec'].PROFILE_SHA256==new['v2_contract'].PROFILE['sha256']
assert new['v2_client'].legacy is new['local']
assert new['v2_provider'].old is new['local']
assert old['local'] is not new['local']
assert all(ns['hlt_v2_modules']()[k] is v for k,v in new.items())
try:new['v2_provider'].installed_provider_bound('GPT','gpt-6-sol',b'{}')
except new['v2_provider'].BudgetError as e:assert str(e).startswith('UNSUPPORTED_CAPABILITY')
else:raise AssertionError('unexpected activation')
assert not any((root/'app'/name).exists() for name in ('hlt_local.py','hlt_v2_codec.py','hlt_v2_provider.py'))
print('CQ02_PACKAGED_BUNDLE PASS legacy_lazy v2_explicit no_optional_files no_activation')
"""
            result=subprocess.run([sys.executable,"-I","-c",script,str(dest)],
                                  cwd=dest,capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            print(result.stdout.strip())
            conflict=script.split("# Explicit load")[0]+"""
import types
sentinel=types.ModuleType('app.hlt_local')
sys.modules['app.hlt_local']=sentinel
app.hlt_local=sentinel
try:ns['hlt_v2_modules']()
except RuntimeError as e:assert str(e)=='HLT_V2_BUNDLE_PARTIAL_MODULES'
else:raise AssertionError('unexpected overwrite')
assert sys.modules['app.hlt_local'] is sentinel and app.hlt_local is sentinel
assert 'app.hlt_v2_codec' not in sys.modules
"""
            result=subprocess.run([sys.executable,"-I","-c",conflict,str(dest)],
                                  cwd=dest,capture_output=True,text=True,timeout=30)
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
