#!/usr/bin/env python3
"""Native additive SAM merging on guarded private clones, never publication."""
import argparse
import datetime
import hashlib
import json
import shlex
import shutil

import vm_lab
from lab_concurrent_smb import target_controller

PROGRAM = r'''
import hashlib,json,os,pathlib,shutil,subprocess,sys,uuid
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm
require_disposable_vm()
source=pathlib.Path(sys.argv[1]);base=pathlib.Path('/var/lib/nas-lab-tests')/('sam-merge-'+uuid.uuid4().hex)
base.mkdir(mode=0o700);parent=base/'recovery-credentials';parent.mkdir(mode=0o700)
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
protected=pathlib.Path('/home/ubuntu/previous-personal-files/personal-photo.txt')
original={str(p):digest(p) for p in (source/'private/passdb.tdb',pathlib.Path('/etc/samba/smb.conf'),pathlib.Path('/etc/selfhost-nas/config.yaml'),protected)}
for name in ('target','incoming','interrupted'):
 b=parent/name;shutil.copytree(source,b)
 # Only these fresh disposable copies are unsealed. Original stays unchanged.
 (b/'credentials-ready.json').unlink()
 for p in (b,*b.rglob('*')):
  p.chmod(0o700 if p.is_dir() else 0o600)
sys.path.insert(0,'/home/ubuntu/nas-source/backend')
from app.services.samba_policy_restore import private_config
for name in ('target','incoming','interrupted'):
 b=parent/name;(b/'smb.conf').write_bytes(private_config(b));(b/'smb.conf').chmod(0o600)
native=r"""
import hashlib,json,os,pathlib,signal,subprocess,sys
sys.path.insert(0,'/home/ubuntu/nas-source/backend')
from app.services import samba_candidate_merge as m,samba_policy_restore as gate
from samba.samba3 import passdb
from samba.dcerpc import samr
base=pathlib.Path(sys.argv[1]);mode=sys.argv[2]
target=base/('incoming' if mode=='source' else 'interrupted' if mode=='kill' else 'target')
fd=os.open(target,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
def check():
 gate.guard(target/'smb.conf',fd)
def raw(path):
 code='import json,os,sys,tdb;db=tdb.open(sys.argv[1],flags=os.O_RDONLY);print(json.dumps({k.hex():db[k].hex() for k in db.keys()}));db.close()'
 p=subprocess.run(['/usr/bin/python3','-I','-c',code,str(path)],capture_output=True,text=True,timeout=20)
 assert p.returncode==0,'Independent opaque TDB read failed'
 return json.loads(p.stdout)
try:
 check();passdb.set_smb_config(str(target/'smb.conf'))
 dest=passdb.PDB('tdbsam:'+str(target/'private/passdb.tdb'))
 names=sorted(row['account_name'] for row in dest.search_users(0));assert names
 sid=str(dest.getsampwnam(names[0]).user_sid).rsplit('-',1)[0]
 assert str(passdb.get_global_sam_sid())==sid
 if mode=='source':
  assert len(names)>=3
  for name in names[1:]:dest.delete_sam_account(dest.getsampwnam(name))
  u=dest.getsampwnam(names[0]);u.workstations='ONLY-MERGE-LAB';u.acct_ctrl|=samr.ACB_DISABLED;u.hours=[0]+[-1]*20;u.bad_password_count=2;u.pw_history=bytes(range(32));dest.update_sam_account(u)
  snapshot=m.capture(dest,sid,check)
  payload=base.parent/'incoming-private.json'
  descriptor=os.open(payload,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
  with os.fdopen(descriptor,'w') as out:json.dump(snapshot,out)
  print(json.dumps({'separate_process_source_capture':True}))
  raise SystemExit(0)
 source=json.loads((base.parent/'incoming-private.json').read_bytes())
 if mode=='verify':
  before=json.loads((base.parent/'target-before-private.json').read_bytes())
  expected={'domain_sid':sid,'accounts':{**before['accounts'],**source['accounts']},'policies':{'format':1,'kind':'samba-native-account-policies','global':before['policies']['global'],'accounts':{**before['policies']['accounts'],**source['policies']['accounts']}}}
  assert m.capture(dest,sid,check)==expected
  print(json.dumps({'fresh_process_exact_readback':True}));raise SystemExit(0)
 if mode in ('normal','kill'):
  # Two clones of the SAME namespace split into two old and one new account.
  # No SID translation or account from another host is implied.
  for name in source['accounts']:dest.delete_sam_account(dest.getsampwnam(name))
 before=raw(target/'private/passdb.tdb')
 if mode=='kill':
  class Killed:
   def __getattr__(self,key):return getattr(dest,key)
   def add_sam_account(self,u):dest.add_sam_account(u);os.kill(os.getpid(),signal.SIGKILL)
  m.merge_database(Killed(),source,sid,check)
 elif mode=='normal':
  descriptor=os.open(base.parent/'target-before-private.json',os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
  with os.fdopen(descriptor,'w') as out:json.dump(m.capture(dest,sid,check),out)
  result=m.merge_database(dest,source,sid,check)
  assert result['existing_accounts']==len(names)-1 and result['added_accounts']==1
  assert not result['access_enabled'] and not result['activation_authorized']
  after=raw(target/'private/passdb.tdb')
  assert all(after[k]==v for k,v in before.items()),'Existing opaque TDB record changed'
  assert not (target/'credentials-ready.json').exists()
  print(json.dumps({'passed':True,'proof':result,'all_existing_TDB_key_values_preserved':True,'source_TDB_key_values_unchanged':True}))
 else:
  # Both clones now contain the same account: must refuse before adding it.
  try:m.merge_database(dest,source,sid,check)
  except ValueError:pass
  else:raise AssertionError('Name overlap accepted')
  assert raw(target/'private/passdb.tdb')==before
  print(json.dumps({'conflict_refused_without_write':True}))
finally:
 os.close(fd)
"""
def run(mode):return subprocess.run(['/usr/bin/python3','-I','-c',native,str(parent),mode],capture_output=True,text=True,timeout=90)
p=run('source')
if p.returncode:raise RuntimeError('Native private source capture failed: '+p.stderr[-1500:])
incoming_before=digest(parent/'incoming/private/passdb.tdb')
p=run('normal')
if p.returncode:raise RuntimeError('Native private merge failed: '+p.stderr[-1500:])
proof=json.loads(p.stdout)
p=run('verify');assert p.returncode==0,json.dumps({'failure':'Fresh readback failed','stderr':p.stderr[-1000:]})
proof.update(json.loads(p.stdout))
p=run('conflict');assert p.returncode==0,json.dumps({'failure':'Conflict proof failed','stderr':p.stderr[-1000:]})
conflict=json.loads(p.stdout)
p=run('kill');assert p.returncode==-9,json.dumps({'failure':'Process-loss proof failed','stderr':p.stderr[-1000:]})
assert not (parent/'interrupted/credentials-ready.json').exists()
assert digest(parent/'incoming/private/passdb.tdb')==incoming_before
assert all(digest(pathlib.Path(p))==value for p,value in original.items())
print(json.dumps({'passed':True,'source_tree_only':True,'private_same_namespace_native_merge':proof,'conflict':conflict,'sigkill_after_native_add_leaves_unsealed_clone':True,'main_configuration_original_bundle_and_protected_file_unchanged':True,'access_enabled':False,'production_nas_contacted':False}))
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
    names=('backend/app/services/samba_candidate_merge.py','backend/app/services/samba_policy.py',
           'backend/app/services/samba_policy_restore.py','scripts/lab_samba_candidate_merge.py')
    result.update(variant=args.variant,recorded_at_utc=datetime.datetime.now(datetime.timezone.utc).isoformat(),
                  source_sha256={n:hashlib.sha256((lab.REPO/n).read_bytes()).hexdigest() for n in names},
                  limits=['Same-namespace private clones only; no SID translation or actual cross-host recovered-user merge',
                          'No main passdb/service publication, local UID/GID mapping workflow or completion marker integration',
                          'SIGKILL is not reboot/physical power loss; no installed upgrade or reliability percentage'])
    (lab.REPO/'docs/validation'/('sam-candidate-merge-'+args.variant+'.json')).write_text(json.dumps(result,indent=2)+'\n')
    print('PASS: guarded private native account merge, preserved opaque old records, conflict refusal and unsealed SIGKILL result')


if __name__=='__main__':main()
