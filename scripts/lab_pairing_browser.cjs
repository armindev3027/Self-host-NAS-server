/* Test native first-owner pairing against a separate private lab configuration. */
const {execFileSync}=require('node:child_process');
const {createRequire}=require('node:module');
const path=require('node:path');
const fs=require('node:fs');
const repo=path.resolve(__dirname,'..');
const python=path.join(repo,'.venv/Scripts/python.exe');
const {chromium}=createRequire(path.join(repo,'.nas-lab/tooling/package.json'))('playwright');
const setup=String.raw`
import sys,json,shlex
sys.path.insert(0,'scripts')
import vm_lab as lab
value=lab.state()
program=r'''
import json,os,pathlib,secrets,subprocess,sys
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm
require_disposable_vm()
configured=subprocess.check_output(['systemctl','show','selfhost-nas-core.service','--property=Environment','--value'],text=True)
assert 'SELFHOST_NAS_REQUIRE_SETUP_TOKEN=1' in configured,'Install the pairing-enabled release before this fixture'
dropin=pathlib.Path('/run/systemd/system/selfhost-nas-core.service.d/pairing-lab.conf')
assert not dropin.exists(),'Another first-owner test is still active'
root=pathlib.Path('/var/lib/nas-lab-tests')/('pairing-'+secrets.token_hex(8));root.mkdir(mode=0o700)
os.environ['SELFHOST_NAS_CONFIG']=str(root/'config.yaml')
os.environ['SELFHOST_NAS_STATE_DIR']=str(root/'state')
sys.path.insert(0,'/opt/selfhost-nas/backend')
from app.config import HubConfig,save_config
from app.services.setup_pairing import ensure_token
cfg=HubConfig();cfg.storage.live_path=cfg.storage.backup_path=cfg.storage.pc_data_path='';cfg.modules.immich.enabled=cfg.modules.filebrowser.enabled=False
save_config(cfg);token=ensure_token()
environment=root/'private.env'
environment.write_text('SELFHOST_NAS_CONFIG='+str(root/'config.yaml')+'\nSELFHOST_NAS_STATE_DIR='+str(root/'state')+'\nSELFHOST_NAS_NOTIF_FILE='+str(root/'notifications.jsonl')+'\nSELFHOST_NAS_SECRET='+secrets.token_hex(32)+'\n')
environment.chmod(0o600)
dropin.parent.mkdir(parents=True,exist_ok=True);dropin.write_text('[Service]\nEnvironmentFile='+str(environment)+'\n');dropin.chmod(0o600)
subprocess.run(['systemctl','stop','smbd.service'],check=True)
subprocess.run(['systemctl','daemon-reload'],check=True)
subprocess.run(['systemctl','restart','selfhost-nas-core.service','selfhost-nas.service'],check=True)
print(json.dumps({'directory':str(root),'token':token,'account':{'username':'pairingowner','password':'pairing-'+secrets.token_urlsafe(24)}}))
'''
fixture=json.loads(lab.ssh(value,'sudo /opt/selfhost-nas/.venv/bin/python -c '+shlex.quote(program)).stdout)
fixture['url']='http://127.0.0.1:'+str(value['http_port'])
print(json.dumps(fixture))
`;
let fixture;
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true,timeout:60000});
 try{
  fixture=JSON.parse(execFileSync(python,['-c',setup],{cwd:repo,encoding:'utf8'}));
  const context=await browser.newContext();
  await context.addInitScript(()=>localStorage.setItem('shnas_lang','en'));
  const page=await context.newPage();
  const deadline=Date.now()+60000;
  while(true){
   try{if((await page.request.get(fixture.url+'/api/health')).ok())break;}catch{}
   if(Date.now()>deadline)throw Error('Fresh-owner fixture did not become healthy');
   await page.waitForTimeout(500);
  }
  const noCode=await page.request.post(fixture.url+'/api/auth/setup',{headers:{'X-Requested-With':'SelfHostNAS'},data:{username:'uninvited',password:'uninvited fixture passphrase'}});
  if(noCode.status()!==403||!(await noCode.json()).detail.includes('installation code'))throw Error('First-owner setup did not require local pairing');
  const state=await (await page.request.get(fixture.url+'/api/auth/state')).text();
  if(state.includes(fixture.token)||!JSON.parse(state).setup_token_required)throw Error('Pairing state leaked or omitted its challenge');
  await page.goto(fixture.url+'/#setup='+fixture.token);
  const code=page.locator('#auth-setup-token');await code.waitFor();
  if(await code.inputValue()!==fixture.token)throw Error('Private setup link did not populate the code');
  await page.waitForURL(url=>!url.hash.includes('setup'),{timeout:10000});
  await page.locator('#auth-user').fill(fixture.account.username);
  await page.locator('#auth-pass').fill(fixture.account.password);
  await page.locator('#auth-confirm').fill(fixture.account.password);
  const created=page.waitForResponse(r=>r.url().endsWith('/api/auth/setup')&&r.request().method()==='POST');
  await page.locator('form button[type=submit]').click();
  if((await created).status()!==200)throw Error('Paired first owner was not created');
  const authenticated=await(await page.request.get(fixture.url+'/api/auth/state')).json();
  if(!authenticated.initialized||!authenticated.authenticated||authenticated.setup_token_required)throw Error('Paired owner did not receive a valid authenticated session');
  const reused=await page.request.post(fixture.url+'/api/auth/setup',{headers:{'X-Requested-With':'SelfHostNAS'},data:{...fixture.account,setup_token:fixture.token}});
  if(reused.status()!==409)throw Error('Installation pairing code could be reused');
  if(await page.evaluate(token=>Object.values(localStorage).some(value=>value.includes(token)),fixture.token))throw Error('Pairing code was persisted in local storage');
  fs.writeFileSync(path.join(repo,'docs/validation/browser-pairing.json'),JSON.stringify({passed:true,browser:browser.version(),
   native_pairing_required:true,uninvited_setup_rejected:true,private_fragment_autofilled_and_removed:true,
   paired_owner_authenticated:true,code_reuse_rejected:true,code_not_in_local_storage:true,production_data_used:false,
   limitations:['Separate fresh application configuration on the owned Ubuntu VM; not a new OS installation']},null,2)+'\n');
  console.log('PASS: native first-owner pairing through the actual browser');
 }finally{
  await browser.close();
  if(fixture){
   execFileSync(python,['-c',String.raw`
import sys,shlex
sys.path.insert(0,'scripts')
import vm_lab as lab
program='''
import pathlib,subprocess,sys
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm
require_disposable_vm()
p=pathlib.Path('/run/systemd/system/selfhost-nas-core.service.d/pairing-lab.conf')
assert p.is_file() and 'EnvironmentFile=/var/lib/nas-lab-tests/pairing-' in p.read_text()
p.unlink()
subprocess.run(['systemctl','daemon-reload'],check=True)
subprocess.run(['systemctl','restart','selfhost-nas-core.service','selfhost-nas.service'],check=True)
'''
lab.ssh(lab.state(),'sudo /opt/selfhost-nas/.venv/bin/python -c '+shlex.quote(program))
`],{cwd:repo,encoding:'utf8'});
  }
 }
})().catch(error=>{console.error(error.message);process.exitCode=1;});
