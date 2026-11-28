import json
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from app.library.manual_queue import ManualQueue, chat_key
from app.library.backup_manager import BackupManager
from app.storage.atomic import atomic_text

A = 'https://chatgpt.com/c/aaa'
B = 'https://chatgpt.com/g/g-p-xyz/c/bbb'

class Regression(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.queue = ManualQueue(self.root / 'manual_queue.json')

    def test_keys(self):
        self.assertEqual(chat_key(B+'?x=1'), 'https://chatgpt.com/c/bbb')
        for url in ['https://chatgpt.com/', 'https://chatgpt.com.evil/c/a', 'http://chatgpt.com/c/a', 'https://chatgpt.com/g/g-p-x/project']:
            self.assertIsNone(chat_key(url))

    def test_independent_restart(self):
        self.queue.create(A, '続けて', count=3)
        self.queue.create(B, sequence=['分析', '実装'])
        self.assertEqual(self.queue.current(A), '続けて')
        self.queue.advance(B)
        self.queue = ManualQueue(self.queue.path)
        self.assertEqual(self.queue.current(B), '実装')
        self.assertEqual(self.queue.get(A)['index'], 0)

    def test_explicit_advance(self):
        self.queue.create(A, sequence=['a'])
        self.assertEqual(self.queue.current(A), self.queue.current(A))
        self.assertEqual(self.queue.get(A)['index'], 0)
        self.assertTrue(self.queue.advance(A))
        self.assertFalse(self.queue.advance(A))
        self.assertIsNone(self.queue.current(A))

    def test_replace_and_clear(self):
        self.queue.create(A, 'a')
        with self.assertRaises(ValueError): self.queue.create(A, 'b')
        self.queue.create(A, 'b', replace=True)
        self.queue.create(B, 'c')
        self.queue.clear(A)
        self.assertIsNone(self.queue.get(A))
        self.assertEqual(self.queue.current(B), 'c')

    def test_reject_invalid(self):
        with self.assertRaises(ValueError): self.queue.create(A, '')
        with self.assertRaises(ValueError): self.queue.create('https://chatgpt.com/', 'a')
        self.queue.path.write_text('[]')
        with self.assertRaises(ValueError): self.queue.create(A, 'a')
        self.assertEqual(self.queue.path.read_text(), '[]')

    def test_atomic_failure(self):
        p = self.root / 'settings.json'
        atomic_text(p, 'old')
        with patch('app.storage.atomic.os.replace', side_effect=OSError('test')):
            with self.assertRaises(OSError): atomic_text(p, 'new')
        self.assertEqual(p.read_text(), 'old')
        self.assertEqual(list(self.root.glob('*.tmp')), [])

    def test_backup_roundtrip(self):
        self.queue.create(A, 'a')
        m = BackupManager(self.root)
        z = self.root / 'ok.zip'
        m.export_zip(z)
        self.queue.clear(A)
        m.import_zip(z)
        self.assertEqual(self.queue.current(A), 'a')

    def test_invalid_backup_no_partial_restore(self):
        p = self.root / 'settings.json'
        p.write_text('{"old": true}')
        z = self.root / 'bad.zip'
        with zipfile.ZipFile(z, 'w') as f:
            f.writestr('manifest.json', json.dumps({'format':'chappy_hub_backup'}))
            f.writestr('data/settings.json', '{}')
            f.writestr('data/chats.json', '{broken')
        with self.assertRaises(ValueError): BackupManager(self.root).import_zip(z)
        self.assertEqual(p.read_text(), '{"old": true}')

if __name__ == '__main__': unittest.main(verbosity=2)
