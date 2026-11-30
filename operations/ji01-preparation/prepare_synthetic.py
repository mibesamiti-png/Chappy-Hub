"""Prepare only the previously accepted, isolated synthetic storage fixture."""
import hashlib, importlib.machinery, importlib.util, json, pathlib, zipfile
ROOT=pathlib.Path(__file__).resolve().parent
expected=json.loads((ROOT/'expected-release.json').read_text())['files']
for name,want in expected.items():
    p=ROOT/name
    raw=p.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=want and raw.endswith(b'\n'):
        candidate=raw[:-1]
        if hashlib.sha256(candidate).hexdigest()==want:
            p.write_bytes(candidate);raw=candidate
    if hashlib.sha256(raw).hexdigest()!=want:
        raise RuntimeError('RELEASE_HASH_MISMATCH:'+name)
loader=importlib.machinery.SourceFileLoader('ji01_release',str(ROOT/'START_GUI.pyw'))
spec=importlib.util.spec_from_loader(loader.name,loader)
release=importlib.util.module_from_spec(spec);loader.exec_module(release)
modules=release.continuation_modules()
preflight=modules['runner_migration_preflight']
store=modules['runner_research_store']
data_root=ROOT/'synthetic_data'
data_root.mkdir(exist_ok=True)
dest=data_root/'research_store.sqlite'
if dest.exists():
    report=store.inspect_store(dest,verify_artifacts=True)
else:
    from run_guard import RunGuard
    guard=RunGuard(data_root/'synthetic_fixture_guard.sqlite')
    guard.acquire('fixture')
    for task in sorted(preflight.TASKS):
        guard.finish_task('fixture',task,'synthetic-v1')
    guard.checkpoint('fixture',{'stage':'synthetic'})
    guard.release('fixture')
    raw=(data_root/'synthetic_fixture_guard.sqlite').read_bytes()
    artifacts={'fixture.json':b'synthetic metadata','fixture.sqlite':b'opaque fixture'}
    registry={'private_catalog':'DO_NOT_OPEN','shared_guard':'DO_NOT_OPEN','readme':'fixture'}
    catalog={'holdout':'sealed; fixture','active_automation':False,'artifacts':{
        name:{'path':'C:/synthetic/outputs/'+name,'size':len(value),'sha256':hashlib.sha256(value).hexdigest()}
        for name,value in artifacts.items()}}
    work=data_root/'synthetic_work.zip';outputs=data_root/'synthetic_outputs.zip'
    with zipfile.ZipFile(work,'w') as z:
        z.writestr(preflight.REGISTRY,json.dumps(registry))
        z.writestr(preflight.CATALOG,json.dumps(catalog))
        z.writestr(preflight.GUARD,raw)
    with zipfile.ZipFile(outputs,'w') as z:
        for name,value in artifacts.items():z.writestr(preflight.OUTPUT_ROOT+name,value)
    report=store.import_pair(work,outputs,dest,approved=True,approved_artifacts=sorted(artifacts))
(ROOT/'preparation-report.json').write_text(json.dumps({
    'scope':'JI01_SYNTHETIC_PREPARATION_ONLY','release':'0.8.61',
    'release_files_verified':6,'store':report,'new_grant':False,'ai_requests':0,
    'real_research_assets_used':False},sort_keys=True,indent=2),encoding='utf-8')
print(json.dumps({'release_files_verified':6,'store':report,'new_grant':False,'ai_requests':0}))
