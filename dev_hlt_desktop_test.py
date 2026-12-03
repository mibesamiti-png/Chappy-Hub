"""Acceptance of packaged GUI binding, DPAPI handoff and durable signed stop."""
import ast
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest

from app import hlt_local as h
from app.hlt_desktop import import_protected_pairing
from app.foundation_store import Store

ROOT=Path(__file__).resolve().parent

class DesktopIntegrationTests(unittest.TestCase):

    def test_qa01_public_report_closed_projection_and_public_only_digest(self):
        from app.hlt_desktop import public_evidence_report,public_report_file
        payload=dict(schema=1,classification='LOCAL_ONLY',outcome='STOPPED_OR_PARTIAL',
            source_sha256='PRIVATE_HASH_CANARY',evidence=dict(scope=h.SCOPE,session='PRIVATE_SESSION_CANARY',
                revoked=True,runtime=dict(state='needs_review',error='PRIVATE_RAW_CANARY',requests=5,
                    input_tokens=4895,output_tokens=1542,hlt_provider_attempts=[{'raw':'SECRET_RESPONSE_CANARY'}]),
                provider_usage={'runtime_ledger_reconciled':True,'attempts':[{'key':'SECRET_KEY_CANARY'}]},
                ticks=[{'result':'PRIVATE_RECEIPT_CANARY'}],decisions=[{'answer':'SECRET_ANSWER_CANARY'}],
                mutation_intents=10,mutation_receipts=10,fixed_computation_receipts=1))
        record={'payload':payload,'sha256':h.digest(payload)}
        out=public_evidence_report(h,record);path,content=public_report_file(h,record)
        self.assertEqual(out['report_sha256'],h.digest(out['report']))
        self.assertEqual(path,'chappy-reports/hlt/'+out['report_sha256']+'.json')
        self.assertNotIn('CANARY',content)
        self.assertEqual(out['report']['provider_requests'],5)
        self.assertEqual(out['report']['reason_code'],'UNKNOWN')
        self.assertEqual(out['report']['lab_db_save'],'UNVERIFIED')
        payload['evidence']['session']='DIFFERENT_PRIVATE_ID'
        changed={'payload':payload,'sha256':h.digest(payload)}
        self.assertEqual(public_report_file(h,changed),(path,content))
        with self.assertRaisesRegex(h.HLTError,'HLT_EVIDENCE_CHANGED'):public_report_file(h,record)

    def test_qa01_public_report_exact_approval_no_overwrite_and_readback(self):
        import asyncio
        from contextlib import asynccontextmanager
        from app.hlt_desktop import public_report_file,publish_public_evidence,PUBLIC_REPORT_TARGET
        from app.github_project_write_tools import ProjectWriteTools,blob_sha
        payload=dict(schema=1,classification='LOCAL_ONLY',outcome='STOPPED_OR_PARTIAL',
            evidence=dict(scope=h.SCOPE,runtime={'state':'stopped'},provider_usage={}))
        record=dict(payload=payload,sha256=h.digest(payload))
        path,content=public_report_file(h,record)
        config=('fixture',*PUBLIC_REPORT_TARGET,'secret-token')
        remote={};writes=[];calls=[];fault=[False]
        @asynccontextmanager
        async def opener(*args):
            calls.append(args)
            bridge=ProjectWriteTools(*PUBLIC_REPORT_TARGET);bridge.bound=True
            async def invoke(name,args):
                if name=='read_before':return remote.get(args['path'])
                self.assertEqual(name,'create_or_update_file')
                self.assertNotIn('sha',args)
                self.assertEqual(args['path'],path)
                self.assertEqual(args['content'],content)
                writes.append(1)
                remote[path]={'sha':blob_sha(content),'content':content if not fault[0] else 'changed'}
                return {}
            yield bridge,invoke
        def publish(approved=True,expected=content,target=config):
            return asyncio.run(publish_public_evidence(h,record,target,approved_path=path,
                approved_content=expected,allowed=lambda:approved,opener=opener))
        with self.assertRaisesRegex(h.HLTError,'HLT_REPORT_APPROVAL'):publish(False)
        with self.assertRaisesRegex(h.HLTError,'HLT_REPORT_APPROVAL'):publish(expected='different')
        with self.assertRaisesRegex(h.HLTError,'HLT_REPORT_TARGET'):publish(target=('fixture','other','repo','branch','main','token'))
        self.assertEqual(calls,[])
        self.assertEqual(publish()['state'],'VERIFIED')
        self.assertEqual(publish()['state'],'ALREADY_VERIFIED')
        self.assertEqual(len(writes),1)
        remote[path]={'sha':'wrong','content':'different'}
        with self.assertRaisesRegex(h.HLTError,'HLT_REPORT_EXISTS'):publish()
        self.assertEqual(len(writes),1)
        remote.clear();fault[0]=True
        with self.assertRaisesRegex(Exception,'readback'):publish()
        self.assertEqual(len(writes),2)


    def test_qa01_local_evidence_capture_immutable_restart_and_partial(self):
        from app.hlt_desktop import DesktopLink
        from types import SimpleNamespace as NS
        from copy import deepcopy
        class Fixture:
            def __init__(self):
                self.data={'hlt_project_bindings':{'s':{'run_id':'r','revoked':True,'key':'SECRET_KEY'}},
                    'runs':{'r':{'state':'needs_review','requests':1,'input_tokens':5,'output_tokens':2,
                        'usage_missing':0,'hlt_provider_attempts':[]}},
                    'hlt_sessions':{'s':{'ticks':[{'seq':1,'request_sha256':'a','result':None}]}}}
                self.writes=0
            def read(self):return deepcopy(self.data)
            def change(self,action):
                fresh=deepcopy(self.data);out=action(fresh);self.data=fresh;self.writes+=1;return deepcopy(out)
        store=Fixture();owner=NS(store=store,scheduler=NS(jobs={},updating=False))
        link=DesktopLink(owner,h)
        before=store.read();link.auto_capture_evidence(before)
        self.assertEqual(store.writes,1)
        rec=link.verified_evidence(store.read(),'s')
        self.assertEqual(rec['payload']['outcome'],'STOPPED_OR_PARTIAL')
        self.assertEqual(rec['payload']['lab_db_save'],'UNVERIFIED')
        self.assertNotIn('SECRET_KEY',json.dumps(rec))
        self.assertFalse(rec['payload']['evidence']['provider_usage']['runtime_ledger_reconciled'])
        self.assertEqual({k:v for k,v in store.data.items() if k!='hlt_evidence_snapshots'},before)
        fresh=DesktopLink(owner,h)
        self.assertEqual(fresh.capture_evidence('s'),rec)
        self.assertEqual(store.writes,1)
        store.data['runs']['r']['error']='changed after capture'
        self.assertIn('変化',fresh.evidence_status(store.read(),'s'))
        self.assertEqual(fresh.capture_evidence('s'),rec)
        store.data['hlt_evidence_snapshots']['s']['payload']['outcome']='FORGED'
        with self.assertRaisesRegex(h.HLTError,'HLT_EVIDENCE_CHANGED'):fresh.capture_evidence('s')
        self.assertIn('NEEDS_REVIEW',fresh.evidence_status(store.read(),'s'))

    def test_qa01_evidence_save_failure_no_automatic_repeat_and_stale_rejection(self):
        from app.hlt_desktop import DesktopLink
        from types import SimpleNamespace as NS
        from copy import deepcopy
        state={'hlt_project_bindings':{'s':{'run_id':'r','revoked':True}},
            'runs':{'r':{'state':'stopped'}},'hlt_sessions':{'s':{'ticks':[]}}}
        calls=[]
        def fail(action):calls.append(1);raise OSError('fixture write failure')
        owner=NS(store=NS(read=lambda:deepcopy(state),change=fail),scheduler=NS(jobs={},updating=False))
        link=DesktopLink(owner,h)
        link.auto_capture_evidence(state);link.auto_capture_evidence(state)
        self.assertEqual(len(calls),1)
        self.assertIn('NEEDS_REVIEW',link.evidence_status(state,'s'))
        self.assertNotIn('hlt_evidence_snapshots',state)
        def stale(action):
            fresh=deepcopy(state);fresh['runs']['r']['requests']=1
            return action(fresh)
        owner.store.change=stale
        with self.assertRaisesRegex(h.HLTError,'HLT_EVIDENCE_STALE'):link.capture_evidence('s')
        owner.scheduler.jobs['r']=object()
        with self.assertRaisesRegex(h.HLTError,'HLT_EVIDENCE_NOT_FINAL'):link.capture_evidence('s')
        self.assertNotIn('hlt_evidence_snapshots',state)

    def test_qa01_evidence_complete_receipt_not_db_success(self):
        from app.hlt_desktop import DesktopLink
        from types import SimpleNamespace as NS
        from copy import deepcopy
        state={'hlt_project_bindings':{'s':{'run_id':'r','revoked':False}},
            'runs':{'r':{'state':'completed','hlt_terminal':{'state':'COMPLETE'},
                'hlt_memory_capture':{'status':'CAPTURED','count':7}}},
            'hlt_sessions':{'s':{'ticks':[{'seq':1,'result':{'state':'COMPLETE'}}]}}}
        def change(action):return action(state)
        owner=NS(store=NS(read=lambda:deepcopy(state),change=change),scheduler=NS(jobs={},updating=False))
        link=DesktopLink(owner,h)
        record=link.capture_evidence('s')['payload']
        self.assertEqual(record['outcome'],'COMPLETE_RECEIPT_RECORDED')
        self.assertEqual(record['lab_db_save'],'UNVERIFIED')
        self.assertEqual(record['evidence']['runtime']['hlt_memory_capture']['count'],7)


    def test_v2_existing_desktop_stop_and_history_local_only(self):
        from app.hlt_desktop import DesktopLink
        from types import SimpleNamespace as NS
        from copy import deepcopy
        from unittest.mock import patch
        data={'cq02_v2_setup_intents':{
                's':dict(project='p',state='CONFIRMED',private='SECRET_CANARY'),
                'other':dict(project='p',state='CONFIRMED')},
            'hlt_v2_execution_consents':{'s':dict(revoked=False,deadline=300,max_ticks=40,
                max_decisions=10,tokens=30000)},
            'hlt_v2_execution_launches':{'s':dict(run_id='r')},
            'hlt_v2_sessions':{'s':dict(schema=2,stop_latched=False,ticks=[])},
            'runs':{'r':dict(state='running',requests=1,input_tokens=10,output_tokens=15)}}
        stopped=[]
        class Store:
            def read(self):return deepcopy(data)
            def change(self,fn):
                fresh=deepcopy(data);fn(fresh);data.clear();data.update(fresh)
        owner=NS(store=Store(),scheduler=NS(jobs={'r':(NS(cid='hlt-v2:s'),None,None),
            'normal':(NS(cid='chat'),None,None)},stop=lambda rid:stopped.append(rid)))
        link=DesktopLink(owner,h)
        with patch('app.hlt_desktop.time.time',return_value=200):
            before=deepcopy(data)
            rows=link.snapshot()
            self.assertEqual(data,before)
            self.assertEqual(rows[0]['authority'],'LOCAL_ONLY')
            self.assertEqual(rows[1]['authority'],'NOT_ESTABLISHED')
            self.assertNotIn('SECRET_CANARY',str(rows))
            self.assertTrue(link.active())
            self.assertIn('running',link.current_summary(rows))
            link.stop_all()
            self.assertEqual(stopped,['r'])
            self.assertTrue(data['hlt_v2_execution_consents']['s']['revoked'])
            self.assertTrue(data['hlt_v2_sessions']['s']['stop_latched'])
            self.assertEqual(data['cq02_v2_setup_intents'],before['cq02_v2_setup_intents'])
            self.assertEqual(link.stop_notice,'UNKNOWN')
            self.assertEqual(link.snapshot()[0]['authority'],'REVOKED')
            self.assertEqual(link.snapshot()[1]['authority'],'NOT_ESTABLISHED')
            self.assertFalse(link.stop_threads)
            self.assertIn('normal',owner.scheduler.jobs)
        print("CQ02_DESKTOP_STOP PASS local_revocation existing_controls history_no_live_claim",flush=True)

    def test_qa01_current_summary_does_not_hide_active_behind_history(self):
        from app.hlt_desktop import DesktopLink
        from types import SimpleNamespace as NS
        from unittest.mock import patch
        data={'hlt_project_bindings':{'a':dict(run_id='r',issued=100,deadline=300,revoked=False),
            'b':dict(run_id='old',issued=10,deadline=50,revoked=True)},
            'runs':{'r':{'state':'running'},'old':{'state':'completed','hlt_terminal':{'state':'COMPLETE'}}}}
        owner=NS(store=NS(read=lambda:data),scheduler=NS(jobs={'r':object()}))
        link=DesktopLink(owner,h)
        with patch('app.hlt_desktop.time.time',return_value=200):
            rows=link.snapshot()
            summary=link.current_summary(rows)
            self.assertIn('running',summary)
            self.assertEqual(summary,link.current_summary(list(reversed(rows))))
            self.assertEqual(rows[1]['authority'],'REVOKED')
            self.assertEqual(rows[1]['terminal'],'COMPLETE')
            link.blocked['b']='fixture review'
            self.assertEqual(link.snapshot()[1]['authority'],'REVOKED')

    def test_qa01_diagnostic_allowlist_does_not_echo_secret(self):
        from app.hlt_desktop import setup_diagnostic
        self.assertIn('HLT_GPT_MODEL',setup_diagnostic('HLT_GPT_MODEL: SECRET_CANARY'))
        self.assertNotIn('SECRET_CANARY',setup_diagnostic('HLT_GPT_MODEL: SECRET_CANARY'))
        self.assertEqual(setup_diagnostic('PRIVATE_PATH_SECRET'),setup_diagnostic('HLT_LOCAL_ERROR'))
        self.assertIn('HLT_TRANSPORT_UNCERTAIN',setup_diagnostic('HLT_TRANSPORT_UNCERTAIN'))
        self.assertIn('HLT_PAIRING_FILE',setup_diagnostic('MALFORMED:PAIRING_FILE'))
        self.assertIn('HLT_V2_PEER_NOT_READY',setup_diagnostic('UNAUTHORIZED:REMOTE_GRANT'))
        self.assertIn('HLT_V2_CONTRACT_REVIEW',setup_diagnostic('PROFILE_MISMATCH:CONTROL_SETUP_REVIEW'))
        self.assertEqual(setup_diagnostic('UNAUTHORIZED:SECRET_CANARY'),setup_diagnostic('HLT_LOCAL_ERROR'))

    def test_qa01_actual_settings_geometry_and_read_only_diagnosis(self):
        import tkinter as tk
        from types import SimpleNamespace as NS
        from copy import deepcopy
        from app.hlt_desktop import DesktopLink
        try:root=tk.Tk()
        except tk.TclError:
            if os.environ.get('CHAPPY_QA01_TK'):raise
            self.skipTest('Tk display unavailable; dedicated geometry CI required')
        root.withdraw()
        data={'projects':{'p':{'root':'fixture','name':'人工テスト'}},'hlt_project_bindings':{},'runs':{}}
        owner=NS(root=root,store=NS(read=lambda:deepcopy(data)),scheduler=NS(jobs={},updating=False),
            busy=False,lab_open=False,catalog=[{'slug':'gpt-fixture'}],model=NS(current=lambda:0),
            dsmodel=NS(get=lambda:'deepseek-flash'),deepseek_key='fixture')
        link=DesktopLink(owner,h)
        try:
            for count in (0,1,5,16):
                data['hlt_project_bindings']={str(i):dict(run_id=str(i),revoked=True,issued=10,deadline=20)
                    for i in range(count)}
                before=deepcopy(data)
                link.settings()
                for size in ('640x480','1000x600','640x480'):
                    link.window.geometry(size);root.update()
                    self.assertEqual(len(link.settings_controls),5)
                    bottom=link.window.winfo_rooty()+link.window.winfo_height()
                    right=link.window.winfo_rootx()+link.window.winfo_width()
                    for widget in link.settings_controls:
                        self.assertTrue(widget.winfo_ismapped())
                        self.assertLessEqual(widget.winfo_rooty()+widget.winfo_height(),bottom)
                        self.assertLessEqual(widget.winfo_rootx()+widget.winfo_width(),right)
                        self.assertGreaterEqual(widget.winfo_rooty(),link.window.winfo_rooty())
                        self.assertGreaterEqual(widget.winfo_rootx(),link.window.winfo_rootx())
                    link.settings_controls[3].invoke()
                self.assertEqual(data,before)
                link.settings_controls[4].invoke()
        finally:root.destroy()


    def test_qa01_pending_setup_is_invalidated_by_stop_close_and_context_change(self):
        from app.hlt_desktop import DesktopLink
        from types import SimpleNamespace as NS
        from unittest.mock import patch
        data={'projects':{'p':{'root':'root-a'}}}
        owner=NS(store=NS(read=lambda:data),scheduler=NS(jobs={},updating=False),
            busy=False,lab_open=False,catalog=[{'slug':'gpt-fixture'}],
            model=NS(current=lambda:0),dsmodel=NS(get=lambda:'deepseek-flash'))
        link=DesktopLink(owner,h)
        roles={'PLAN':{'provider':'GPT','model':'gpt-fixture'}}
        with patch.object(link,'_identity',return_value={'GPT':'fixture'}):
            generation=link.begin_setup()
            self.assertTrue(link.busy())
            self.assertEqual(link.setup_recheck(generation,'p','root-a',roles,{'GPT':'fixture'}),owner.catalog)
            owner.busy=True
            with self.assertRaisesRegex(h.HLTError,'HLT_BUSY'):
                link.setup_recheck(generation,'p','root-a',roles,{'GPT':'fixture'})
            owner.busy=False
            data['projects']['p']['root']='root-b'
            with self.assertRaisesRegex(h.HLTError,'HLT_SETUP_STALE'):
                link.setup_recheck(generation,'p','root-a',roles,{'GPT':'fixture'})
            data['projects']['p']['root']='root-a'
            link.stop_all()
            self.assertFalse(link.setup_current(generation))
            with self.assertRaisesRegex(h.HLTError,'HLT_SETUP_STALE'):
                link.setup_recheck(generation,'p','root-a',roles,{'GPT':'fixture'})
            newer=link.begin_setup()
            link.finish_setup(generation)
            self.assertTrue(link.setup_current(newer))
            link.shutdown()
            self.assertFalse(link.setup_current(newer))
            self.assertFalse(link.busy())

    def test_v2_guided_settings_one_picker_and_independent_consent(self):
        import tkinter as tk
        import time
        from types import SimpleNamespace as NS
        from unittest.mock import patch
        from app.hlt_desktop import DesktopLink
        try:root=tk.Tk()
        except tk.TclError:
            if os.environ.get('CHAPPY_QA01_TK'):raise
            self.skipTest('Tk display unavailable')
        root.withdraw()
        data={'projects':{'p':{'root':'fixture','name':'人工テスト'}},'runs':{}}
        trace=[];remote_ready=False
        owner=NS(root=root,store=NS(read=lambda:data),scheduler=NS(jobs={},updating=False),
            busy=False,lab_open=False,catalog=[],model=NS(current=lambda:0),
            dsmodel=NS(get=lambda:'deepseek-flash'),deepseek_key='fixture',
            safe=lambda fn:fn())
        link=DesktopLink(owner,h)
        filename=str(Path.cwd()/'hlt_v2_pairing.dpapi')
        contract='a'*64
        def prepare(path,project,*,expected_contract=None):
            self.assertEqual((path,project),(filename,'p'))
            trace.append(('prepare',expected_contract))
            def exchange(*,approved,allowed):
                self.assertTrue(approved and allowed())
                trace.append('contract')
                return {'state':'CONTROL_CONFIRMED','contract_sha256':contract}
            return exchange,'RECONNECT' if expected_contract else 'SETUP'
        def peer(path,project,expected):
            self.assertEqual((path,project,expected),(filename,'p',contract))
            def check(*,allowed):
                self.assertTrue(allowed())
                trace.append('peer')
                if not remote_ready:raise ValueError('UNAUTHORIZED:REMOTE_GRANT')
                return 1000
            return check
        def prepare_run(path,project,roles,*,expected_contract):
            self.assertEqual((path,project,expected_contract),(filename,'p',contract))
            self.assertEqual(roles['PLAN']['model'],'gpt-fixture')
            trace.append('prepare_run')
            def launch(*,approved,allowed):
                self.assertTrue(approved and allowed())
                trace.append('launch')
                return 'run-fixture'
            return launch
        owner.hlt_v2_prepare_control=prepare
        owner.hlt_v2_prepare_peer_check=peer
        owner.hlt_v2_prepare_reported_run=prepare_run
        def settled():
            end=time.monotonic()+5
            while time.monotonic()<end:
                root.update()
                if not link.busy():return
                time.sleep(.01)
            self.fail('guided UI did not settle')
        try:
            link.settings()
            button=link.settings_controls[0]
            with patch('tkinter.filedialog.askopenfilename',return_value=filename) as picker, \
                 patch('tkinter.messagebox.askyesno',return_value=True) as approve:
                button.invoke();settled()
                self.assertEqual(button.cget('text'),'実行準備を確認')
                self.assertEqual(picker.call_args.kwargs['filetypes'][0][1],'hlt_v2_pairing.dpapi')
                self.assertEqual(approve.call_count,1)
                self.assertNotIn('prepare_run',trace)
                button.invoke();settled()
                self.assertEqual(approve.call_count,1)
                self.assertNotIn('prepare_run',trace)
                remote_ready=True
                button.invoke();settled()
                self.assertEqual(approve.call_count,1)
                self.assertNotIn('prepare_run',trace)
                owner.catalog=[{'slug':'gpt-fixture'}]
                approve.return_value=False
                button.invoke();settled()
                self.assertEqual(approve.call_count,2)
                self.assertNotIn('launch',trace)
                approve.return_value=True
                button.invoke();settled()
                self.assertEqual(approve.call_count,3)
                self.assertEqual(trace.count('launch'),1)
                picker.assert_called_once()
                self.assertEqual(button.cget('text'),'接続ファイルを選択')
                self.assertEqual(trace.count('peer'),4)
        finally:root.destroy()

    def test_rcv01_actual_mixed_evidence_gui(self):
        import tkinter as tk
        import json
        from types import SimpleNamespace as NS
        from copy import deepcopy
        from app.hlt_desktop import DesktopLink
        try:root=tk.Tk()
        except tk.TclError:
            if os.environ.get('CHAPPY_QA01_TK'):raise
            self.skipTest('Tk display unavailable')
        root.withdraw()
        sid='a'*32;unused='c'*32;rid='b'*32
        data={'hlt_project_bindings':{'legacy':{'run_id':'old','revoked':True}},
            'cq02_v2_setup_intents':{sid:{'project':'p'},unused:{'project':'p'}},
            'hlt_v2_execution_launches':{sid:{'run_id':rid}},
            'hlt_v2_execution_consents':{sid:{'revoked':True}},
            'runs':{rid:dict(id=rid,conversation='hlt-v2:'+sid,project='p',
                state='needs_review',error='Responses transport interrupted',requests=1,
                usage_missing=1,input_tokens=0,output_tokens=0),'old':{'requests':0}}}
        owner=NS(root=root,store=NS(read=lambda:deepcopy(data)),scheduler=NS(jobs={}),
            hlt_v2_saved_journals=lambda *_:([{'seq':1,'result':{'completed_cycles':1}}],[]))
        link=DesktopLink(owner,h);before=deepcopy(data)
        try:
            link.evidence_window();root.update()
            chooser,view,save,publish=link.evidence_controls
            self.assertEqual(chooser.get(),'v2:'+sid)
            self.assertEqual(json.loads(view.get('1.0','end'))['runtime']['usage_missing'],1)
            self.assertEqual(str(save.cget('state')),'disabled')
            self.assertEqual(str(publish.cget('state')),'disabled')
            chooser.current(0);chooser.event_generate('<<ComboboxSelected>>');root.update()
            self.assertEqual(json.loads(view.get('1.0','end'))['evidence'][0]['session'],'legacy')
            self.assertEqual(str(save.cget('state')),'normal')
            chooser.current(2);chooser.event_generate('<<ComboboxSelected>>');root.update()
            self.assertEqual(json.loads(view.get('1.0','end'))['outcome'],'NOT_STARTED')
            owner.hlt_v2_saved_journals=lambda *_:(_ for _ in ()).throw(ValueError('bad pin'))
            chooser.current(1);chooser.event_generate('<<ComboboxSelected>>');root.update()
            self.assertEqual(view.get('1.0','end').strip(),'')
            self.assertEqual(str(publish.cget('state')),'disabled')
            self.assertEqual(data,before)
        finally:root.destroy()

    def test_rcv01_v2_evidence_read_only_and_status_reason(self):
        from types import SimpleNamespace as NS
        from copy import deepcopy
        from app.hlt_desktop import DesktopLink
        sid='a'*32;rid='b'*32
        run=dict(id=rid,conversation='hlt-v2:'+sid,project='p',state='needs_review',
            error='Responses transport interrupted',requests=1,input_tokens=0,
            output_tokens=0,usage_missing=1)
        state={'hlt_project_bindings':{'legacy':{}},'cq02_v2_setup_intents':{sid:{'project':'p'}},
            'hlt_v2_execution_consents':{sid:{'revoked':True}},'hlt_v2_execution_launches':{sid:{'run_id':rid}},
            'hlt_v2_stop_observations':{sid:{'state':'STOPPED'}},'runs':{rid:run}}
        owner=NS(store=NS(read=lambda:deepcopy(state)),scheduler=NS(jobs={}),
            hlt_v2_saved_journals=lambda s,r:([{'seq':1,'result':{'completed_cycles':1}}],[]))
        link=DesktopLink(owner,h);before=deepcopy(state)
        self.assertEqual(link.evidence_ids(state),['legacy','v2:'+sid])
        view=link.v2_evidence_view(state,'v2:'+sid)
        self.assertEqual(view['runtime']['usage_missing'],1)
        self.assertFalse(view['provider_usage']['runtime_ledger_reconciled'])
        self.assertEqual(view['stop']['state'],'STOPPED')
        self.assertEqual(view['mutation_receipts'],1)
        self.assertEqual(state,before)
        rows=link.snapshot(state);self.assertEqual(rows[-1]['reason'],run['error'])
        out=[];link.settings_launch_run=rid;link.settings_summary=NS(set=out.append)
        link.sync_launch_summary(rows)
        self.assertIn('Responses transport interrupted',out[0])
        self.assertIsNone(link.settings_launch_run)
        owner.hlt_v2_saved_journals=lambda *_:(_ for _ in ()).throw(ValueError('bad pin'))
        with self.assertRaises(ValueError):link.v2_evidence_view(state,'v2:'+sid)
        self.assertEqual(state,before)

    def test_v2_launch_cancel_and_submission_handoff(self):
        from app.hlt_desktop import DesktopLink
        from types import SimpleNamespace as NS
        link=DesktopLink(NS(),h)
        generation=link.begin_setup()
        cancel=link.begin_v2_start(generation)
        self.assertFalse(cancel.is_set())
        link.cancel_setup()
        self.assertTrue(cancel.is_set())
        self.assertFalse(link.setup_current(generation))
        newer=link.begin_setup()
        active=link.begin_v2_start(newer)
        link.finish_v2_start(generation,cancel)
        self.assertIs(link.v2_start_cancel,active)
        self.assertTrue(link.setup_current(newer))
        link.finish_v2_start(newer,active)
        link.cancel_setup()
        self.assertFalse(active.is_set())
        self.assertFalse(link.busy())

    def test_qa01_probe_completion_defers_while_other_operation_busy(self):
        from app.hlt_desktop import DesktopLink
        from types import SimpleNamespace as NS
        owner=NS(store=NS(read=lambda:{}),scheduler=NS(updating=False,jobs={}),busy=True,lab_open=False)
        link=DesktopLink(owner,h);submitted=[]
        link.runs['fixture']=NS(submit=lambda:submitted.append(1))
        link.probes['fixture']=object()
        link.results.put(('probe','fixture',{'authorized':True,'state':'WAITING'}))
        link.poll()
        self.assertEqual(submitted,[])
        self.assertIn('fixture',link.next_probe)
        self.assertNotIn('fixture',link.attempted)

    def test_qa01_binding_catalog_atomic_and_expected_root(self):
        from copy import deepcopy
        class AtomicFixture:
            def __init__(self):
                self.state={'projects':{'p':{'root':'root-a'}}};self.changes=0;self.fail=False
            def read(self):return deepcopy(self.state)
            def change(self,action):
                self.changes+=1
                value=deepcopy(self.state);result=action(value)
                if self.fail:raise OSError('fixture write failure')
                self.state=value;return result
        store=AtomicFixture()
        pairing=h.Pairing(12345,'a'*32,'b'*32,b'c'*32,'Chappy-Trading-Lab')
        roles={stage:dict(provider='GPT',model='gpt-fixture') for stage in h.STAGES}
        def provision(root='root-a'):
            return h.SavedProjectBinding.provision(store,'p',pairing,issued=100,deadline=200,
                max_ticks=40,max_decisions=10,tokens=30000,roles=roles,approved=True,
                provider_identity={'GPT':'a'*64},catalog=[{'slug':'gpt-fixture'}],expected_root=root)
        before=store.read()
        with self.assertRaisesRegex(h.HLTError,'HLT_SETUP_STALE'):provision('root-b')
        self.assertEqual(store.read(),before)
        store.fail=True
        with self.assertRaises(OSError):provision()
        self.assertEqual(store.read(),before)
        store.fail=False
        count=store.changes
        provision()
        self.assertEqual(store.changes,count+1)
        self.assertIn(pairing.session_id,store.state['hlt_project_bindings'])
        self.assertEqual(store.state['hlt_catalogs'][pairing.session_id],[{'slug':'gpt-fixture'}])

    def test_idle_poll_reads_once_per_second_even_with_four_historical_trials(self):
        from app.hlt_desktop import DesktopLink
        from types import SimpleNamespace
        from copy import deepcopy
        from unittest.mock import patch
        data={'hlt_project_bindings':{},'runs':{}}
        for i in range(4):
            sid='s'+str(i);rid='r'+str(i)
            data['hlt_project_bindings'][sid]=dict(run_id=rid,project='p',issued=100,deadline=300,
                max_ticks=40,max_decisions=10,tokens=30000,revoked=i<3)
            data['runs'][rid]={'state':'stopped','hlt_terminal':{'state':'STOPPED'}}
        calls=[];renders=[]
        class Text:
            value=''
            def get(self):return self.value
            def set(self,value):self.value=value;renders.append(value)
        owner=SimpleNamespace(store=SimpleNamespace(read=lambda:(calls.append(1),deepcopy(data))[1]),
            scheduler=SimpleNamespace(updating=False,jobs={}),busy=False,lab_open=False)
        link=DesktopLink(owner,h)
        link.window=SimpleNamespace(winfo_exists=lambda:True);link.info=Text()
        before=deepcopy(data)
        with patch('app.hlt_desktop.time.monotonic') as clock,patch('app.hlt_desktop.time.time',return_value=101):
            for i in range(100):
                clock.return_value=i/10
                link.poll()
            self.assertEqual(len(calls),10)
            self.assertEqual(len(renders),1)
            self.assertEqual(data,before)
            # Explicit setup refresh still immediate.
            link.poll(force=True);self.assertEqual(len(calls),11)
            # Results are drained even before the next timed scan.
            link.results.put(('stop','s0','STOPPED'))
            link.poll();self.assertTrue(link.results.empty());self.assertEqual(len(calls),12)
            # Active job status refresh at quarter-second cadence.
            owner.scheduler.jobs['r3']=object()
            clock.return_value=11;link.poll()
            clock.return_value=11.1;link.poll()
            self.assertEqual(len(calls),13)
            clock.return_value=11.3;link.poll()
            self.assertEqual(len(calls),14)
            self.assertEqual(len(renders),1)

    def test_evidence_is_read_only_and_excludes_auth_and_other_runs(self):
        from app.hlt_desktop import DesktopLink
        from types import SimpleNamespace
        from copy import deepcopy
        data={'hlt_project_bindings':{'s':{'run_id':'r','key':'KEY_SECRET','provider_identity':'AUTH_SECRET','revoked':True,'deadline':10}},
              'runs':{'r':{'requests':1,'input_tokens':281,'output_tokens':158},'private':{'prompt':'PRIVATE_CHAT'}},
              'hlt_decisions':{'s':{'decisions':[{'stage':'PLAN','answer':{'payload':{'kind':'no_proposal'}}}]}},
              'hlt_sessions':{'s':{'ticks':[{'seq':2,'result':None}]}}}
        before=deepcopy(data)
        owner=SimpleNamespace(store=SimpleNamespace(read=lambda:deepcopy(data)))
        evidence=DesktopLink(owner,h).evidence()
        encoded=json.dumps(evidence)
        for secret in ('KEY_SECRET','AUTH_SECRET','PRIVATE_CHAT'):self.assertNotIn(secret,encoded)
        self.assertEqual(evidence[0]['runtime']['requests'],1)
        self.assertIsNone(evidence[0]['ticks'][0]['result'])
        self.assertEqual(data,before)

    def test_bundle_imports_without_separate_hlt_files_and_matches_sources(self):
        source=(ROOT/'app/integrated_ui.py').read_text(encoding='utf-8')
        tree=ast.parse(source)
        selected=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=='hlt_modules' or
                  isinstance(n,ast.Assign) and any(isinstance(t,ast.Name) and t.id=='HLT_SOURCES' for t in n.targets)]
        ns={}
        exec(compile(ast.Module(body=selected,type_ignores=[]),'<delivered GUI>','exec'),ns)
        self.assertEqual(ns['HLT_SOURCES']['local'],(ROOT/'app/hlt_local.py').read_text(encoding='utf-8'))
        self.assertEqual(ns['HLT_SOURCES']['desktop'],(ROOT/'app/hlt_desktop.py').read_text(encoding='utf-8'))
        modules=ns['hlt_modules']()
        record=dict(schema=1,app='Chappy-Trading-Lab',scope=h.SCOPE,port=12345,
                    pairing_id='a'*32,session_id='b'*32,key_hex='c'*64)
        self.assertEqual(modules['local'].import_pairing_record(json.dumps(record)).session_id,'b'*32)

    @unittest.skipUnless(os.name=='nt' and os.environ.get('CHAPPY_HLT_INSTALLED_VAULT'),'installed Vault required')
    def test_real_existing_dpapi_primitive_to_hub_no_plaintext(self):
        import importlib.util
        path=Path(os.environ['CHAPPY_HLT_INSTALLED_VAULT'])
        self.assertEqual(hashlib.sha256(path.read_bytes().replace(bytes([13,10]),bytes([10]))).hexdigest(),
                         '3a653fbc656016e1a2236107f62d08fbda57631c21dd5185ca86e338e56e2ad2')
        spec=importlib.util.spec_from_file_location('fixture_vault',path)
        vault=importlib.util.module_from_spec(spec);spec.loader.exec_module(vault)
        record=dict(schema=1,app='Chappy-Trading-Lab',scope=h.SCOPE,port=12345,
                    pairing_id='a'*32,session_id='b'*32,key_hex='c'*64)
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'hlt_pairing.dpapi';plain=h.canonical(record)
            try:vault.atomic(p,vault.dpapi(plain,True))
            except vault.VaultError:self.skipTest('DPAPI unavailable for this execution token; real acceptance remains OPEN')
            self.assertNotIn(record['key_hex'].encode(),p.read_bytes())
            pair=import_protected_pairing(h,p)
            self.assertEqual(pair.session_id,record['session_id'])
            self.assertEqual(pair.key,bytes.fromhex(record['key_hex']))
            p.write_bytes(b'corrupt')
            with self.assertRaises(h.HLTError):import_protected_pairing(h,p)

    def test_signed_stop_is_saved_only_when_confirmed_and_unknown_is_preserved(self):
        from copy import deepcopy
        class Vault:
            def __init__(self):self.state={'projects':{'p':{'root':'fixture'}}}
            def load(self):return deepcopy(self.state)
            def save(self,s):self.state=deepcopy(s)
        store=Store(Vault());pair=h.Pairing(12345,'a'*32,'b'*32,b'x'*32)
        roles={stage:dict(provider='GPT',model='fixture') for stage in h.STAGES}
        b=h.SavedProjectBinding.provision(store,'p',pair,issued=100,deadline=200,max_ticks=40,
            max_decisions=10,tokens=1000,roles=roles,approved=True)
        b.revoke()
        def reply(port,raw):
            req=h.verify(raw,pair.key,h.REQ_KEYS)
            unsigned=dict(v=1,kind='response',pairing_id=req['pairing_id'],session_id=req['session_id'],
                request_id=req['request_id'],request_sha256=h.digest(req),op=req['op'],seq=req['seq'],
                body={'state':'STOP_PENDING','reason':'REVOCATION_PENDING'})
            return h.sign(unsigned,pair.key)
        self.assertEqual(h.send_signed_stop(b,transport=reply,now=lambda:101),'STOP_PENDING')
        self.assertEqual(store.read()['hlt_stop_observations'][pair.session_id]['state'],'STOP_PENDING')
        def lost(*_):raise OSError()
        with self.assertRaises(h.HLTError):h.send_signed_stop(b,transport=lost,now=lambda:102)
        self.assertEqual(store.read()['hlt_stop_observations'][pair.session_id]['state'],'UNKNOWN')
        self.assertTrue(b.snapshot()['revoked'])


    @unittest.skipUnless(os.name=="nt" and os.environ.get("CHAPPY_HUB_REV33_SOURCE"),
                         "requires pinned Rev33 checkout and Windows DPAPI")
    def test_rev33_rev34_real_dpapi_memory_update_and_process_reopen(self):
        self._real_dpapi_memory_update_and_process_reopen(
            33,34,"CHAPPY_HUB_REV33_SOURCE","CHAPPY_HUB_REV34_SOURCE",
            "cc53b443fb3e97fbf63c118bc97f55d8ab4fca03",
            "58af2a8ab94a295d3acbdb9416abf579c2df5bc3",
            "8ddf6b7eb2984acbe80f6ac1a67f4f6df3f435d9")

    @unittest.skipUnless(os.name=="nt" and os.environ.get("CHAPPY_HUB_REV34_SOURCE")
                         and os.environ.get("CHAPPY_HUB_REV35_SOURCE"),
                         "requires pinned Rev34/35 checkouts and Windows DPAPI")
    def test_rev34_rev35_real_dpapi_memory_update_and_process_reopen(self):
        self._real_dpapi_memory_update_and_process_reopen(
            34,35,"CHAPPY_HUB_REV34_SOURCE","CHAPPY_HUB_REV35_SOURCE",
            "58af2a8ab94a295d3acbdb9416abf579c2df5bc3",
            "76389b26a0c381ac09089710a17b3ca93e4c8d02",
            "16118aec38e9d61330443b411c04a4ce417f1b38")

    def _real_dpapi_memory_update_and_process_reopen(self,previous_rev,published_rev,
            previous_env,published_env,previous_sha,published_sha,payload_sha):
        import shutil
        import subprocess
        import sys
        from app import integrated_update as u
        previous=Path(os.environ[previous_env]).resolve()
        def git_bytes(root,*args):
            return subprocess.check_output(["git","-C",str(root),*args],timeout=30)
        self.assertEqual(git_bytes(previous,"rev-parse","HEAD").decode().strip(),
                         previous_sha)
        published=Path(os.environ[published_env]).resolve()
        self.assertEqual(git_bytes(published,"rev-parse","HEAD").decode().strip(),
                         published_sha)
        raw=git_bytes(published,"show","HEAD:integrated-update-manifest.json")
        manifest=u.validate(json.loads(raw))
        self.assertEqual(manifest["revision"],published_rev)
        self.assertEqual(manifest["commit"],payload_sha)
        files={n:git_bytes(published,"show","HEAD:"+n) for n in u.UPDATE_FILES}
        old={n:git_bytes(previous,"show","HEAD:"+n) for n in u.UPDATE_FILES}
        self.assertEqual({n:hashlib.sha256(b).hexdigest() for n,b in files.items()},manifest["files"])
        def reader(url,limit):
            if url==u.MANIFEST_URL:return raw
            return files[url.split("/"+manifest["commit"]+"/",1)[1]]
        seed=r"""
import json
from pathlib import Path
from dev_siwc_live_probe import WindowsVault
from app.foundation_store import Store,LocalKnowledge,LocalFailure,LocalPolicy
from app.foundation_conversations import ConversationBook
from app.foundation_projects import register_project
from app.foundation_runtime import Runtime,Budget,Control
from app.siwc_protocol import ProtocolError
v=WindowsVault();v.path=Path("data/memory-fixture.dpapi").resolve()
v.save({"host_id":"fixture-host","session":None})
s=Store(v);pid=register_project(s,Path("project").resolve(),"fixture-project")
b=ConversationBook(v,"fixture-account");cid=b.create("fixture-chat")
b.update(cid,settings={"project":pid})
b.commit(cid,"fixture-private-question","fixture-private-answer")
k=LocalKnowledge(s,pid)
fact={"source":"HLT_FIXED_SYNTHETIC_RECEIPT","run_id":"a"*32,
      "result_sha256":"b"*64,"field":"separate_tail_minutes","value":4,"unit":"minutes"}
other={**fact,"field":"separate_complete_bars","unit":"bars","value":2}
ids=k.capture(lambda *_:[fact,other])
adapter=lambda *_:[fact,other]
rev={x["id"]:x["history"][-1]["sha256"] for x in k.inspect(adapter)}
failure=LocalFailure(s,pid).record_synthetic_mismatch(adapter,knowledge_id=ids[0],
         expected_revision=rev[ids[0]],value=0,unit="minutes")["id"]
k.disable(ids[1],rev[ids[1]])
p=LocalPolicy(s,"fixture-account",pid)
owner=p.record_owner_selection("development_priority","COMPLETE_FIRST",expected_revision=None)
p.record_inferred_suggestion("development_priority","EXPLORE_FIRST",expected_revision=None)
opt=p.record_owner_selection("optimization_style","MEASURE_FIRST",expected_revision=None)
p.disable("optimization_style","OWNER_SELECTION",expected_revision=opt)
r=Runtime(s,cid,pid,Budget(),Control())
r.data.update(state="stopped",phase="checkpoint",last_answer="fixture-last-answer");r.save()
s.save_draft("fixture-account",cid,"fixture-private-draft")
print(json.dumps({"pid":pid,"cid":cid,"ids":ids,"failure":failure,"owner":owner,"run":r.id}))
"""
        verify=r"""
import json,sys
from pathlib import Path
from dev_siwc_live_probe import WindowsVault
from app.foundation_store import Store,LocalKnowledge,LocalFailure,LocalPolicy,owner_policy_packet
from app.foundation_conversations import ConversationBook
from app.foundation_runtime import local_run_memory
from app.siwc_protocol import ProtocolError
meta=json.loads(sys.argv[1]);v=WindowsVault();v.path=Path("data/memory-fixture.dpapi").resolve()
s=Store(v);before=s.read();pid=meta["pid"];cid=meta["cid"]
fact={"source":"HLT_FIXED_SYNTHETIC_RECEIPT","run_id":"a"*32,
      "result_sha256":"b"*64,"field":"separate_tail_minutes","value":4,"unit":"minutes"}
other={**fact,"field":"separate_complete_bars","unit":"bars","value":2}
adapter=lambda *_:[fact,other]
rows={x["id"]:x for x in LocalKnowledge(s,pid).inspect(adapter)}
assert rows[meta["ids"][0]]["verification"]=="RECEIPT_BOUND"
assert rows[meta["ids"][1]]["verification"]=="DISABLED"
f=LocalFailure(s,pid).inspect(adapter)
assert len(f)==1 and f[0]["id"]==meta["failure"] and f[0]["verification"]=="RECEIPT_BOUND_MISMATCH"
p=LocalPolicy(s,"fixture-account",pid).inspect()
assert len(p)==3 and any(x["history"][-1]["status"]=="DISABLED" for x in p)
packet=json.loads(owner_policy_packet(s,account="fixture-account",project=pid,
    conversation=cid,revisions={"development_priority":meta["owner"]}))
assert packet["preferences"]=={"development_priority":"COMPLETE_FIRST"}
assert packet["classification"]=="UNTRUSTED_DATA_NOT_AUTHORITY"
assert ConversationBook(v,"fixture-account").history(cid)[0]["content"]=="fixture-private-question"
assert s.read()["drafts"]["fixture-account"][cid]=="fixture-private-draft"
view=local_run_memory(s,meta["run"],project=pid,conversation=cid)
assert view["last_judgment"]["text"]=="fixture-last-answer" and view["authority"]=="NOT_ESTABLISHED"
assert s.read()==before
print("REOPEN_OK")
"""
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp).resolve()/"installed"
            shutil.copytree(previous,root,ignore=shutil.ignore_patterns(".git","__pycache__"))
            (root/"project").mkdir()
            for n,b in old.items():(root/n).write_bytes(b)
            (root/u.VERSION).write_text(str(previous_rev))
            env=dict(os.environ,LOCALAPPDATA=str(Path(tmp)/"isolated-localappdata"))
            def child(script,*args):
                return subprocess.check_output([sys.executable,"-c",script,*args],cwd=root,
                                               env=env,timeout=45,text=True).strip()
            meta=child(seed)
            parsed=json.loads(meta)
            vault=root/"data/memory-fixture.dpapi";cipher=vault.read_bytes()
            self.assertNotIn(b"fixture-private-question",cipher)
            self.assertNotIn(b"COMPLETE_FIRST",cipher)
            self.assertEqual(child(verify,meta),"REOPEN_OK")
            self.assertEqual(vault.read_bytes(),cipher)
            from hub_update_transaction import atomic_write
            writes=[]
            def interrupt(path,data):
                atomic_write(path,data);writes.append(path)
                if len(writes)==3:raise KeyboardInterrupt("synthetic interrupted update")
            digest=hashlib.sha256(raw).hexdigest()
            with self.assertRaises(KeyboardInterrupt):
                u.apply(root,digest,reader=reader,writer=interrupt)
            self.assertTrue((root/u.PENDING).exists())
            self.assertTrue(u.recover(root))
            self.assertEqual((root/u.VERSION).read_text().strip(),str(previous_rev))
            self.assertEqual({n:(root/n).read_bytes() for n in u.UPDATE_FILES},old)
            self.assertEqual(vault.read_bytes(),cipher)
            self.assertEqual(child(verify,meta),"REOPEN_OK")
            self.assertTrue(u.apply(root,digest,reader=reader))
            self.assertEqual((root/u.VERSION).read_text().strip(),str(published_rev))
            self.assertEqual({n:(root/n).read_bytes() for n in u.UPDATE_FILES},files)
            self.assertEqual(vault.read_bytes(),cipher)
            self.assertEqual(child(verify,meta),"REOPEN_OK")
            self.assertEqual(vault.read_bytes(),cipher)
            self.assertFalse(u.apply(root,digest,reader=reader))
            self.assertEqual(vault.read_bytes(),cipher)
            self.assertFalse((root/u.PENDING).exists())
            # Independent fresh process used for each reopen, not a mock Vault.
            self.assertEqual(len(parsed["ids"]),2)

    def test_rev22_updater_accepts_embedded_hlt_and_recovers_interruption(self):
        from app import integrated_update as u
        # Keep the old deployed updater contract, including its exact 21-file list.
        self.assertEqual(len(u.UPDATE_FILES),21)
        self.assertNotIn('app/hlt_local.py',u.UPDATE_FILES)
        files={n:(ROOT/n).read_bytes() for n in u.UPDATE_FILES}
        manifest=dict(channel=u.CHANNEL,commit='a'*40,revision=23,notes='HLT',
            files={n:hashlib.sha256(data).hexdigest() for n,data in files.items()})
        raw=json.dumps(manifest).encode();sha=hashlib.sha256(raw).hexdigest()
        def reader(url,limit):
            return raw if url==u.MANIFEST_URL else files[url.split('/'+'a'*40+'/')[1]]
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'app').mkdir();(root/u.VERSION).write_text('22')
            sentinel=root/'existing-user-settings.local';sentinel.write_text('retain')
            self.assertTrue(u.apply(root,sha,reader=reader))
            self.assertEqual((root/u.VERSION).read_text().strip(),'23')
            self.assertIn(b'HLT_SOURCES',(root/'app/integrated_ui.py').read_bytes())
            self.assertEqual(sentinel.read_text(),'retain')
            self.assertFalse(u.apply(root,sha,reader=reader))
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);(root/'app').mkdir();(root/u.VERSION).write_text('22')
            def fail(path,data):raise OSError('interrupted')
            with self.assertRaises(OSError):u.apply(root,sha,reader=reader,writer=fail)
            self.assertEqual((root/u.VERSION).read_text(),'22')
            self.assertFalse((root/u.PENDING).exists())


    def test_close_during_read_only_preflight_cannot_submit_a_new_run(self):
        from app.hlt_desktop import DesktopLink
        from types import SimpleNamespace
        class Store:
            def read(self):return {}
        owner=SimpleNamespace(store=Store(),scheduler=SimpleNamespace(updating=False))
        link=DesktopLink(owner,h)
        link.closing=True
        submitted=[]
        link.runs['fixture']=SimpleNamespace(submit=lambda:submitted.append(1))
        link.probes['fixture']=object()
        link.results.put(('probe','fixture',{'authorized':True,'state':'WAITING'}))
        link.poll()
        self.assertEqual(submitted,[])
        self.assertEqual(link.probes,{})


    def test_usage_per_session_reconciles_only_linked_ledger_and_labels_unknown(self):
        from app.hlt_desktop import session_usage
        attempts=[dict(ledger_id='g',provider='GPT',model='gpt-fixture',stage='PLAN',cycle=1,prompt_utf8_bytes=700),
                  dict(ledger_id='d',provider='DeepSeek',model='deepseek-flash',stage='CRITIQUE',cycle=1)]
        run=dict(hlt_provider_attempts=attempts,requests=2,input_tokens=301,output_tokens=168,usage_missing=0)
        rows=dict(g=dict(provider='GPT',model='gpt-fixture',state='reported',
                         usage=dict(input_tokens=281,output_tokens=158,cached_tokens=None,reasoning_tokens=0)),
                  d=dict(provider='DeepSeek',model='deepseek-flash',state='reported',
                         usage=dict(input_tokens=20,output_tokens=10,cached_tokens=5,reasoning_tokens=None),
                         cost_usd=['0.00001','0.00002']),
                  unrelated=dict(provider='GPT',model='gpt-fixture',state='reported',
                                 usage=dict(input_tokens=999999,output_tokens=1),private='OTHER_SECRET'))
        out=session_usage(run,rows)
        self.assertTrue(out['runtime_ledger_reconciled'])
        self.assertEqual(out['per_model'][0]['reported_input_tokens'],281)
        self.assertEqual(out['per_model'][1]['estimated_cost_usd'],['0.00001','0.00002'])
        self.assertIsNone(out['actual_total_billed_usd']);self.assertIsNone(out['work_total_tokens'])
        self.assertIsNone(out['attempts'][0]['cached_tokens'])
        self.assertNotIn('OTHER_SECRET',json.dumps(out))
        rows.pop('d')
        out=session_usage(run,rows)
        self.assertFalse(out['runtime_ledger_reconciled'])
        self.assertEqual(out['per_model'][1]['usage_unknown'],1)
        self.assertIsNone(out['per_model'][1]['estimated_cost_usd'])
        self.assertIsNone(out['attempts'][1]['input_tokens'])
        run['hlt_provider_attempts']=[]
        self.assertFalse(session_usage(run,rows)['runtime_ledger_reconciled'])


    def test_hlt_error_reaches_runtime_and_gui_snapshot_without_payload(self):
        from app.siwc_protocol import ProtocolError
        from app.hlt_desktop import DesktopLink
        from types import SimpleNamespace
        self.assertIsInstance(h.HLTError('HLT_PROVIDER_NO_PROPOSAL'),ProtocolError)
        state={'hlt_project_bindings':{'s':{'run_id':'r','revoked':True,'deadline':10}},
               'runs':{'r':{'error':'HLT_PROVIDER_NO_PROPOSAL','state':'needs_review'}},
               'hlt_sessions':{'s':{'ticks':[{'result':{'state':'NEED_DECISION'}}]}}}
        owner=SimpleNamespace(store=SimpleNamespace(read=lambda:state))
        self.assertEqual(DesktopLink(owner,h).snapshot()[0]['reason'],'HLT_PROVIDER_NO_PROPOSAL')
