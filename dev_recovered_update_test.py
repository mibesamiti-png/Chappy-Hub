"""Offline tests for the recovered Hub's update integration (synthetic files only)."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import hub_update as u
import hub_update_transaction as t
import hub_launch as l
from app.update_check import check

class RecoveredUpdateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        (self.root/'app').mkdir()
        (self.root/'app/example.py').write_bytes(b'VALUE = 1\n')
        (self.root/'hub_version.txt').write_bytes(b'0.13.0\n')
        self.data = b'VALUE = 2\n'
        self.manifest = {'version':'0.13.1','commit':'a'*40,'files':{'app/example.py':u.sha(self.data)}}
    def test_channel_isolation(self):
        self.assertTrue(u.MANIFEST.endswith('/recovered-update-channel/recovered-update-manifest.json'))
        self.assertFalse(check(self.root, lambda: {**self.manifest,'version':'0.12.5'})['available'])
    def test_status_and_apply(self):
        self.assertEqual(check(self.root, lambda:self.manifest)['files'],1)
        payload = u.stage(self.root,self.manifest,fetch=lambda url,limit:self.data)
        self.assertTrue(t.apply_verified(self.root,payload))
        self.assertEqual(u.current(self.root),'0.13.1')
        self.assertEqual((self.root/'app/example.py').read_bytes(),self.data)
        self.assertFalse(check(self.root,lambda:self.manifest)['available'])
    def test_integrity_reject(self):
        with self.assertRaises(ValueError):
            u.stage(self.root,self.manifest,fetch=lambda url,limit:b'wrong')
        self.assertEqual(u.current(self.root),'0.13.0')
        self.assertEqual((self.root/'app/example.py').read_bytes(),b'VALUE = 1\n')
    def test_rollback(self):
        payload=u.stage(self.root,self.manifest,fetch=lambda url,limit:self.data)
        def writer(path,data):
            if path.name=='hub_version.txt': raise OSError('injected failure')
            t.atomic_write(path,data)
        with self.assertRaises(OSError):t.apply_verified(self.root,payload,writer=writer)
        self.assertEqual(u.current(self.root),'0.13.0')
        self.assertEqual((self.root/'app/example.py').read_bytes(),b'VALUE = 1\n')
    def test_lock(self):
        with l.exclusive(self.root):
            with self.assertRaises(l.BusyError):
                with l.exclusive(self.root):pass
        with l.exclusive(self.root):pass

if __name__=='__main__':unittest.main()
