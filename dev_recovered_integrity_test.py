import ast
import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from app.library.chat_manager import ChatManager
from app.library.project_manager import ProjectManager
from app.library.memo_manager import MemoManager
from app.library.people_manager import PeopleManager
from app.library.activity_history import ActivityHistoryManager
from app.presets.manager import PresetManager
from app.storage.settings import SettingsManager
from app.storage.atomic import atomic_bytes, guarded_text
from app.library.backup_manager import BackupManager

class IntegrityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_corrupt_data_preserved(self):
        cases = [
            ('chats.json', ChatManager, lambda m:m.add('new','https://chatgpt.com/c/test')),
            ('projects.json', ProjectManager, lambda m:m.add({'name':'new'})),
            ('memos.json', MemoManager, lambda m:m.add('TODO','new')),
            ('people.json', PeopleManager, lambda m:m.add({'name':'new'})),
            ('activity_history.json', ActivityHistoryManager, lambda m:m.append(event_type='test',title='new')),
            ('presets.json', PresetManager, lambda m:m.upsert('new','new')),
            ('settings.json', SettingsManager, lambda m:m.save({'new':True})),
        ]
        for name, factory, mutate in cases:
            with self.subTest(name=name):
                path = self.root/name
                m=factory(path)
                for raw in [b'{broken',b'null',b'[1]']:
                    path.write_bytes(raw)
                    with self.assertRaises(ValueError): mutate(m)
                    self.assertEqual(path.read_bytes(),raw)

    def test_folders_preserved(self):
        m = ChatManager(self.root/'chats.json')
        m.folders_path.write_bytes(b'[1]')
        with self.assertRaises(ValueError): m.save_folders(['new'])
        self.assertEqual(m.folders_path.read_bytes(),b'[1]')

    def test_atomic_write_failure(self):
        p=self.root/'settings.json'; p.write_bytes(b'{}')
        with patch('app.storage.atomic.os.replace',side_effect=OSError('simulated')):
            with self.assertRaises(OSError): guarded_text(p,'{"new":true}')
        self.assertEqual(p.read_bytes(),b'{}')
        self.assertEqual(list(self.root.glob('*.tmp')),[])

    def backup_fixture(self, chats):
        p=self.root/'settings.json'; p.write_bytes(b'{"old":true}')
        c=self.root/'chats.json'; c.write_bytes(b'[{"name":"old"}]')
        z=self.root/'test.zip'
        with zipfile.ZipFile(z,'w') as f:
            f.writestr('manifest.json','{"format":"chappy_hub_backup"}')
            f.writestr('data/settings.json','{"new":true}')
            f.writestr('data/chats.json',chats)
        return p,c,z

    def test_invalid_backup_prevalidation(self):
        for raw in [b'{broken',b'[1]']:
            p,c,z=self.backup_fixture(raw)
            with self.assertRaises(ValueError): BackupManager(self.root).import_zip(z)
            self.assertEqual(p.read_bytes(),b'{"old":true}')
            self.assertEqual(c.read_bytes(),b'[{"name":"old"}]')

    def test_partial_restore_rollback(self):
        p,c,z=self.backup_fixture(b'[{"name":"new"}]')
        def fail_second(path,raw):
            if path == c: raise OSError('simulated write failure')
            atomic_bytes(path,raw)
        with patch('app.library.backup_manager.atomic_bytes',side_effect=fail_second):
            with self.assertRaises(OSError): BackupManager(self.root).import_zip(z)
        self.assertEqual(p.read_bytes(),b'{"old":true}')
        self.assertEqual(c.read_bytes(),b'[{"name":"old"}]')

    def test_restore_and_export(self):
        p,c,z=self.backup_fixture(b'[{"name":"new"}]')
        m=BackupManager(self.root)
        self.assertEqual(m.import_zip(z)['restored'],['settings.json','chats.json'])
        self.assertEqual(json.loads(p.read_bytes()),{'new':True})
        out=self.root/'export.zip';m.export_zip(out)
        with zipfile.ZipFile(out) as f: self.assertIsNone(f.testzip())
        old=out.read_bytes()
        with patch('app.library.backup_manager.os.replace',side_effect=OSError('simulated')):
            with self.assertRaises(OSError):m.export_zip(out)
        self.assertEqual(out.read_bytes(),old)

    def test_legacy_runtime_namespace(self):
        # Inspect actual initialization, without importing unavailable Qt.
        tree=ast.parse(Path('app/self_development.py').read_text())
        klass=next(x for x in tree.body if isinstance(x,ast.ClassDef) and x.name=='SelfDevelopmentManager')
        init=next(x for x in klass.body if isinstance(x,ast.FunctionDef) and x.name=='__init__')
        self.assertTrue(any(isinstance(x,ast.Constant) and x.value=='self_development_recovered' for x in ast.walk(init)))
        default=next(x for x in klass.body if isinstance(x,ast.FunctionDef) and x.name=='_default_state')
        values={k.value:v.value for x in ast.walk(default) if isinstance(x,ast.Dict) for k,v in zip(x.keys,x.values) if isinstance(k,ast.Constant) and isinstance(v,ast.Constant)}
        self.assertFalse(values['active'])
        self.assertFalse(values['auto_retry_timeout'])
        self.assertFalse(values['auto_continue_interrupted'])

if __name__=='__main__':unittest.main()
