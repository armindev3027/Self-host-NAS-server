#!/usr/bin/env python3
"""Same-version application recovery using only labeled disposable Docker volumes."""
import datetime
import hashlib
import json
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
import urllib.parse
import uuid

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
from app.config import HubConfig
from app.services.filebrowser_profile import FILEBROWSER_IMAGE
from app.services.stack_orchestrator import render_filebrowser_config_yaml


def main():
    owner=uuid.uuid4().hex
    label='selfhost-nas.filebrowser-lab='+owner
    volumes=[]
    containers=[]
    def command(args,data=None):
        result=subprocess.run(['docker',*args],input=data,capture_output=True,timeout=180)
        if result.returncode:
            # Logs/configuration may contain generated bootstrap credentials.
            private=Path(__file__).resolve().parents[1]/'.nas-lab/filebrowser-drill-last.log'
            private.write_bytes(result.stdout+b'\n'+result.stderr)
            raise RuntimeError('Disposable FileBrowser command failed: '+str(args[:2]))
        return result.stdout
    def owned(kind,name):
        row=json.loads(command([kind,'inspect',name]))[0] if kind=='volume' else json.loads(command(['inspect',name]))[0]
        labels=row.get('Labels') if kind=='volume' else row['Config'].get('Labels')
        if (labels or {}).get('selfhost-nas.filebrowser-lab')!=owner:
            raise RuntimeError('Disposable fixture ownership mismatch')
    def volume(suffix):
        name='nas-fb-lab-'+owner[:12]+'-'+suffix
        command(['volume','create','--label',label,name])
        volumes.append(name)
        return name
    def mount(name,target,ro=False):
        return ['--mount','type=volume,source='+name+',target='+target+(',readonly' if ro else '')]
    def helper(args,data=None,mounts=()):
        return command(['run','--rm','-i','--network','none','--label',label,'--user','0:0',*mounts,'--entrypoint','/bin/sh',FILEBROWSER_IMAGE,'-ec',args],data)
    def api(port,method,path,body=None,token='',extra_headers=None):
        encoded=json.dumps(body).encode() if body is not None else None
        headers={'Content-Type':'application/json'}
        headers.update(extra_headers or {})
        if token: headers['Authorization']='Bearer '+token
        request=urllib.request.Request('http://127.0.0.1:'+str(port)+'/files'+path,data=encoded,headers=headers,method=method)
        try:
            with urllib.request.urlopen(request,timeout=15) as response:
                return response.status,response.read()
        except urllib.error.HTTPError as error:
            return error.code,error.read()
    def start(data,files,suffix):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0))
            port=sock.getsockname()[1]
        name='nas-fb-lab-'+owner[:12]+'-'+suffix
        command(['run','-d','--name',name,'--label',label,'--network','bridge','-p','127.0.0.1:'+str(port)+':80',*mount(data,'/home/filebrowser/data'),*mount(files,'/srv'),FILEBROWSER_IMAGE])
        containers.append(name)
        for _ in range(45):
            try:
                if api(port,'GET','/health')[0]==200: return name,port
            except OSError: pass
            time.sleep(1)
        raise RuntimeError('Disposable FileBrowser did not become healthy; logs retained privately by Docker until fixture cleanup')
    def login(port,username,password):
        status,body=api(port,'POST','/api/auth/login?username='+urllib.parse.quote(username),extra_headers={'X-Password':urllib.parse.quote(password,safe='')})
        if status!=200: raise RuntimeError('FileBrowser fixture login failed with HTTP '+str(status))
        # Upstream returns a JWT as a text response.
        token=body.decode().strip().strip('"')
        if token.startswith('{'):
            document=json.loads(body)
            token=document.get('token') or document.get('accessToken') or ''
        if not token: raise RuntimeError('FileBrowser fixture login returned no token')
        return token
    try:
        data,files,recovered_data,recovered_files=[volume(key) for key in ('meta','files','recovered-meta','recovered-files')]
        cfg=HubConfig()
        cfg.storage.pc_data_path=cfg.storage.backup_path=cfg.storage.archive_path=''
        cfg.modules.immich.enabled=False
        cfg.modules.mirror_backup.enabled=False
        helper('cat > /metadata/config.yaml; printf "synthetic private document" > /content/document.txt; chown -R 1000:1000 /metadata /content; chmod 750 /metadata /content; chmod 600 /metadata/config.yaml',render_filebrowser_config_yaml(cfg).encode(),[*mount(data,'/metadata'),*mount(files,'/content')])
        password=secrets.token_urlsafe(30)
        accounts={'fixtureowner':password,'fixturealpha':secrets.token_urlsafe(30),'fixturebeta':secrets.token_urlsafe(30)}
        # Same stdin-based offline command as the Hub; no server touches SQLite.
        command(['run','--rm','-i','--network','none','--read-only','--tmpfs','/tmp','--label',label,*mount(data,'/home/filebrowser/data'),*mount(files,'/srv'),FILEBROWSER_IMAGE,'user','set','fixtureowner','--password','-a','-c','/home/filebrowser/data/config.yaml'],(password+'\n').encode())
        for username,user_password in accounts.items():
            if username=='fixtureowner':continue
            command(['run','--rm','-i','--network','none','--read-only','--tmpfs','/tmp','--label',label,*mount(data,'/home/filebrowser/data'),*mount(files,'/srv'),FILEBROWSER_IMAGE,'user','set',username,'--password','-c','/home/filebrowser/data/config.yaml'],(user_password+'\n').encode())
        source,port=start(data,files,'source')
        token=login(port,'fixtureowner',password)
        for username,user_password in accounts.items():login(port,username,user_password)
        status,body=api(port,'GET','/api/resources?source=CloudData&path=/',token=token)
        if status!=200 or b'document.txt' not in body: raise RuntimeError('Original FileBrowser resource listing failed: '+str(status))
        command(['stop','--time','30',source])
        row=json.loads(command(['inspect',source]))[0]
        if row['State']['ExitCode']!=0: raise RuntimeError('FileBrowser did not stop cleanly')
        helper('cp -a /source-meta/. /target-meta/; cp -a /source-files/. /target-files/',mounts=[*mount(data,'/source-meta',True),*mount(files,'/source-files',True),*mount(recovered_data,'/target-meta'),*mount(recovered_files,'/target-files')])
        owned('container',source)
        command(['rm',source]);containers.remove(source)
        recovered,new_port=start(recovered_data,recovered_files,'recovered')
        restored_token=login(new_port,'fixtureowner',password)
        for username,user_password in accounts.items():login(new_port,username,user_password)
        status,body=api(new_port,'GET','/api/resources?source=CloudData&path=/',token=restored_token)
        if status!=200 or b'document.txt' not in body: raise RuntimeError('Restored FileBrowser resource listing failed')
        status,_=api(new_port,'POST','/api/auth/login?username=fixtureowner',extra_headers={'X-Password':'incorrect-fixture-passphrase'})
        if status not in (401,403): raise RuntimeError('Wrong password was not rejected')
        original=helper('sha256sum /content/document.txt',mounts=mount(files,'/content',True)).decode().split()[0]
        restored=helper('sha256sum /content/document.txt',mounts=mount(recovered_files,'/content',True)).decode().split()[0]
        assert original==restored==hashlib.sha256(b'synthetic private document').hexdigest()
        report={'passed':True,'recorded_at_utc':datetime.datetime.now(datetime.timezone.utc).isoformat(),
                'image':FILEBROWSER_IMAGE,'synthetic_data_only':True,'production_data_used':False,
                'offline_stdin_owner_creation':True,'source_cleanly_stopped':True,'fresh_volume_recovery':True,
                'restored_account_login':True,'restored_file_listing':True,'wrong_password_rejected':True,
                'source_container_removed_before_recovery_start':True,'restored_password_accounts':len(accounts),
                'original_and_restored_sha256':original,
                'limits':['Same-version clean-stop recovery only; no cross-version migration or physical power-loss claim','Three account logins and owner file listing verified; custom non-owner path scopes are not inferred','Hub orchestration and SMB/FileBrowser permission equivalence are separate tests','This app-volume recovery does not restore OS users or activate a complete Hub external bundle']}
        target=Path(__file__).resolve().parents[1]/'docs/validation/filebrowser-recovery.json'
        target.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
        print('PASS: actual pinned FileBrowser login, clean-stop recovery and file preservation')
    finally:
        for name in reversed(containers):
            owned('container',name)
            command(['rm','-f',name])
        for name in reversed(volumes):
            owned('volume',name)
            command(['volume','rm',name])


if __name__=='__main__': main()
