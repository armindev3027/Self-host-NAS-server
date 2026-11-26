#!/usr/bin/env python3
"""Different-SID private SAM candidates with real reserved UNIX identities."""
import argparse
import datetime
import hashlib
import json
import shlex
import shutil

import vm_lab
from lab_concurrent_smb import target_controller

PROGRAM=r'''
import hashlib,json,os,pathlib,shutil,subprocess,sys,uuid
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm
require_disposable_vm()
sys.path.insert(0,'/home/ubuntu/nas-source/backend')
from app.services.samba_policy_restore import private_config
source=pathlib.Path(sys.argv[1]);base=pathlib.Path('/var/lib/nas-lab-tests')/('sid-map-'+uuid.uuid4().hex)
base.mkdir(mode=0o700);parent=base/'recovery-credentials';parent.mkdir(mode=0o700)
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
original={str(p):digest(p) for p in (source/'private/passdb.tdb',source/'credentials-ready.json',pathlib.Path('/etc/samba/smb.conf'),pathlib.Path('/etc/selfhost-nas/config.yaml'),pathlib.Path('/var/lib/samba/private/passdb.tdb'),pathlib.Path('/home/ubuntu/previous-personal-files/personal-photo.txt'))}
rows=json.loads((source/'credentials-ready.json').read_bytes())['targets']
def private_json(path,data):
 fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 with os.fdopen(fd,'w') as out:json.dump(data,out)
private_json(base/'rows-private.json',rows)
incoming=parent/'incoming';shutil.copytree(source,incoming);(incoming/'credentials-ready.json').unlink()
for p in (incoming,*incoming.rglob('*')):p.chmod(0o700 if p.is_dir() else 0o600)
(incoming/'smb.conf').write_bytes(private_config(incoming))
target=parent/'target';target.mkdir(mode=0o700)
for name in ('private','state','lock','cache','pid','rpc'):(target/name).mkdir(mode=0o700)
(target/'smb.conf').write_bytes(private_config(target));(target/'smb.conf').chmod(0o600)
# Initialize an empty native private SAM and a fresh local SID, never the main configuration.
p=subprocess.run(['pdbedit','-s',str(target/'smb.conf'),'-L'],capture_output=True,text=True,timeout=30);assert p.returncode==0
for p in (target,*target.rglob('*')):p.chmod(0o700 if p.is_dir() else 0o600)
native=r"""
import hashlib,json,os,pathlib,signal,subprocess,sys
sys.path.insert(0,'/home/ubuntu/nas-source/backend')
from app.services import samba_candidate_merge as m,samba_sid_mapping as sidmap,samba_policy_restore as gate
from samba.samba3 import passdb
from samba.dcerpc import samr
base=pathlib.Path(sys.argv[1]);mode=sys.argv[2]
bundle=base/'recovery-credentials'/('incoming' if mode=='source' else 'interrupted' if mode=='kill' else 'target')
fd=os.open(bundle,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
def check():gate.guard(bundle/'smb.conf',fd)
def confirm_identity(row):
 code='import json,sys;sys.path.insert(0,"/home/ubuntu/nas-source/backend");from app.services.recovery_accounts import _confirm;print(json.dumps(_confirm(json.load(sys.stdin))))'
 p=subprocess.run(['/opt/selfhost-nas/.venv/bin/python','-I','-c',code],input=json.dumps(row),capture_output=True,text=True,timeout=20)
 assert p.returncode==0,'Native locked UNIX confirmation failed'
 return json.loads(p.stdout)
def write(name,value):
 descriptor=os.open(base/name,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
 with os.fdopen(descriptor,'w') as out:json.dump(value,out)
def raw():
 code='import json,os,sys,tdb;db=tdb.open(sys.argv[1],flags=os.O_RDONLY);print(json.dumps({k.hex():db[k].hex() for k in db.keys()}));db.close()'
 p=subprocess.run(['/usr/bin/python3','-I','-c',code,str(bundle/'private/passdb.tdb')],capture_output=True,text=True,timeout=20)
 assert p.returncode==0,'Independent TDB read failed'
 return json.loads(p.stdout)
try:
 check();passdb.set_smb_config(str(bundle/'smb.conf'));db=passdb.PDB('tdbsam:'+str(bundle/'private/passdb.tdb'))
 sid=str(passdb.get_global_sam_sid())
 if mode=='source':
  names=sorted(row['account_name'] for row in db.search_users(0));assert len(names)==3
  u=db.getsampwnam(names[-1]);u.workstations='SID-MAP-ONLY';u.acct_ctrl|=samr.ACB_DISABLED;u.hours=[0]+[-1]*20;u.bad_password_count=2;u.pw_history=bytes(range(32));db.update_sam_account(u)
  write('source-private.json',m.capture(db,sid,check));print(json.dumps({'separate_process_source_capture':True}));raise SystemExit(0)
 source=json.loads((base/'source-private.json').read_bytes());rows=json.loads((base/'rows-private.json').read_bytes())
 assert sid!=source['domain_sid'],'A genuinely different destination SID is required'
 names=sorted(source['accounts']);selected=names[:2] if mode=='bootstrap' else names[2:]
 subset={'domain_sid':source['domain_sid'],'accounts':{n:source['accounts'][n] for n in selected},'policies':{'format':1,'kind':'samba-native-account-policies','global':source['policies']['global'],'accounts':{n:source['policies']['accounts'][n] for n in selected}}}
 rows=[r for r in rows if r['target'] in selected]
 if mode=='verify':
  before=json.loads((base/'before-private.json').read_bytes());result=json.loads((base/'result-private.json').read_bytes())
  mapped={n:dict(subset['accounts'][n]) for n in selected}
  for row in result['mapping']:
   n=row['target'];mapped[n].update(user_sid=row['target_sid'],group_sid=sid+'-513',domain='NASRECOVERY')
   if mapped[n]['home_dir']:mapped[n]['home_dir']='\\\\NASRECOVERY\\'+n
   if mapped[n]['profile_path']:mapped[n]['profile_path']='\\\\NASRECOVERY\\'+n+'\\profile'
  expected={'domain_sid':sid,'accounts':{**before['accounts'],**mapped},'policies':{'format':1,'kind':'samba-native-account-policies','global':before['policies']['global'],'accounts':{**before['policies']['accounts'],**subset['policies']['accounts']}}}
  assert m.capture(db,sid,check)==expected
  for row in result['mapping']:
   from samba.dcerpc.security import dom_sid
   assert db.getsampwsid(dom_sid(row['target_sid'])).username==row['target']
  print(json.dumps({'fresh_process_full_readback_and_sid_lookup':True}));raise SystemExit(0)
 before=raw()
 if mode in ('policy-conflict','identity-conflict','name-conflict'):
  confirm=confirm_identity
  if mode=='policy-conflict':subset['policies']['global']['min password length']+=1
  if mode=='identity-conflict':
   def confirm(row):return {**confirm_identity(row),'uid':row['uid']+1}
  try:sidmap.remap_and_merge(db,subset,sid,'NASRECOVERY',rows,check,confirm)
  except ValueError:pass
  else:raise AssertionError('Incompatible source was accepted')
  assert raw()==before
  print(json.dumps({'refused_before_allocator_or_account_changes':True}));raise SystemExit(0)
 if mode=='kill':
  native_db=db
  class Killed:
   def __getattr__(self,name):return getattr(native_db,name)
   def add_sam_account(self,u):native_db.add_sam_account(u);os.kill(os.getpid(),signal.SIGKILL)
  db=Killed()
 if mode=='normal':write('before-private.json',m.capture(db,sid,check))
 result=sidmap.remap_and_merge(db,subset,sid,'NASRECOVERY',rows,check,confirm_identity)
 assert result['sid_mapping_verified'] and not result['access_enabled'] and not result['activation_authorized']
 if mode=='normal':
  after=raw();old_keys={k:v for k,v in before.items() if bytes.fromhex(k).startswith((b'USER_',b'RID_'))}
  assert len(old_keys)==4 and all(after[k]==v for k,v in old_keys.items()),'Old account or RID-index records changed'
  write('result-private.json',result)
 assert not (bundle/'credentials-ready.json').exists()
 print(json.dumps({'passed':True,'existing_accounts':result['existing_accounts'],'added_accounts':result['added_accounts'],'native_rid_allocation_and_real_locked_local_identity_confirmation':True,'old_account_and_rid_index_records_preserved':mode=='normal'}))
finally:os.close(fd)
"""
def run(mode):return subprocess.run(['/usr/bin/python3','-I','-c',native,str(base),mode],capture_output=True,text=True,timeout=90)
def passed(mode):
 p=run(mode)
 if p.returncode:raise RuntimeError('Private SID mapping phase '+mode+' failed: '+p.stderr[-1800:])
 return json.loads(p.stdout)
passed('source');source_hash=digest(incoming/'private/passdb.tdb')
bootstrap=passed('bootstrap');assert bootstrap['added_accounts']==2 and bootstrap['existing_accounts']==0
interrupted=parent/'interrupted';shutil.copytree(target,interrupted);(interrupted/'smb.conf').write_bytes(private_config(interrupted))
policy_conflict=passed('policy-conflict');identity_conflict=passed('identity-conflict')
normal=passed('normal');assert normal['existing_accounts']==2 and normal['added_accounts']==1
readback=passed('verify');name_conflict=passed('name-conflict')
p=run('kill');assert p.returncode==-9,'Private native addition was not interrupted as expected'
assert not (interrupted/'credentials-ready.json').exists()
assert digest(incoming/'private/passdb.tdb')==source_hash
assert all(digest(pathlib.Path(p))==value for p,value in original.items())
print(json.dumps({'passed':True,'source_tree_only':True,'different_native_standalone_sid_namespaces':True,'private_merge':normal,'fresh_readback':readback,'global_policy_conflict':policy_conflict,'local_identity_conflict':identity_conflict,'existing_name_conflict':name_conflict,'sigkill_after_actual_mapped_account_add_leaves_unsealed_clone':True,'original_sealed_bundle_main_passdb_config_and_protected_file_unchanged':True,'source_snapshot_and_incoming_database_unchanged':True,'access_enabled':False,'production_nas_contacted':False}))
'''


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--variant',choices=('ubuntu','debian12'),default='debian12')
    args=p.parse_args();lab=vm_lab if args.variant=='ubuntu' else target_controller()
    if shutil.disk_usage(lab.REPO).free < 6*1024**3:raise RuntimeError('Keep at least 6 GiB host headroom')
    lab.mark_guest();lab.upload_source()
    name='recovery-credentials-ubuntu-native.json' if args.variant=='ubuntu' else 'recovery-credentials-native.json'
    source=json.loads((lab.REPO/'docs/validation'/name).read_text())['private_bundle']
    result=json.loads(lab.ssh(lab.state(),'sudo /opt/selfhost-nas/.venv/bin/python -c '+shlex.quote(PROGRAM)+' '+shlex.quote(source),timeout=600).stdout)
    names=('backend/app/services/samba_candidate_merge.py','backend/app/services/samba_sid_mapping.py',
           'backend/app/services/samba_policy.py','backend/app/services/samba_policy_restore.py',
           'backend/app/services/recovery_accounts.py','scripts/lab_samba_sid_mapping.py')
    result.update(variant=args.variant,recorded_at_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                  source_sha256={n:hashlib.sha256((lab.REPO/n).read_bytes()).hexdigest() for n in names},
                  limits=['Different-SID private candidate engine only; no full recovered-host activation or main publication',
                          'Existing reserved Linux accounts are reused for native confirmation; no new Linux identities or real network hosts are created',
                          'Native process isolation with private test payload files; production provenance/transport/marker/controller integration remains open',
                          'Standard primary group only; custom profile/path metadata refused; no extra group/ACL/session migration',
                          'No installed upgrade, reboot/physical power loss, new soak or statistical reliability percentage'])
    (lab.REPO/'docs/validation'/('sam-sid-mapping-'+args.variant+'.json')).write_text(json.dumps(result,indent=2)+'\n')
    print('PASS: different-SID private merge, native RID reservations, real locked UNIX confirmations, fresh readback and refusal/process-loss checks')


if __name__=='__main__':main()
