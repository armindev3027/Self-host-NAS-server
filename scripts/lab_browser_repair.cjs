/* Owner review through the real UI; only a metadata-only crashed lab worker. */
const {execFileSync}=require('node:child_process');
const {createRequire}=require('node:module');
const path=require('node:path');
const fs=require('node:fs');
const repo=path.resolve(__dirname,'..');
const python=path.join(repo,'.venv/Scripts/python.exe');
const {chromium}=createRequire(path.join(repo,'.nas-lab/tooling/package.json'))('playwright');
const fixture=JSON.parse(execFileSync(python,['-c',`
import sys,json
sys.path.insert(0,'scripts')
import vm_lab as lab
v=lab.state()
account=json.loads(lab.ssh(v,'sudo cat /var/lib/nas-lab-tests/test-account.json').stdout)
print(json.dumps({'url':'http://127.0.0.1:'+str(v['http_port']),'account':account}))
`],{cwd:repo,encoding:'utf8'}));
function guest(program){
 return JSON.parse(execFileSync(python,['-c',`
import sys,json,shlex
sys.path.insert(0,'scripts')
import vm_lab as lab
print(lab.ssh(lab.state(),'sudo /opt/selfhost-nas/.venv/bin/python -c '+shlex.quote(${JSON.stringify(program)})).stdout)
`],{cwd:repo,encoding:'utf8'}));
}
const make=String.raw`
import hashlib,json,os,pathlib,subprocess,sys
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm
require_disposable_vm()
sys.path.insert(0,'/opt/selfhost-nas/backend')
from app.operations import operation_history
assert not operation_history()['needs_review'],'Earlier review is pending; refusing to add a repair fixture'
sample=pathlib.Path('/home/ubuntu/previous-personal-files/personal-photo.txt')
active=subprocess.run(['systemctl','is-active','--quiet','smbd.service']).returncode==0
code="import os; from app.operations import Operation; op=Operation('storage'); print(op.id,flush=True); os._exit(0)"
env=dict(os.environ,SELFHOST_NAS_STATE_DIR='/var/lib/selfhost-nas',PYTHONPATH='/opt/selfhost-nas/backend')
identifier=subprocess.check_output(['/opt/selfhost-nas/.venv/bin/python','-c',code],env=env,text=True).strip()
assert len(identifier)==32 and all(c in '0123456789abcdef' for c in identifier)
print(json.dumps({'id':identifier,'original_sha256':hashlib.sha256(sample.read_bytes()).hexdigest(),'samba_active':active,'metadata_only_fixture':True}))
`;
(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true,timeout:60000});
 const results=[];
 try{
  for(const lang of ['en','fa']){
   const context=await browser.newContext({viewport:{width:1280,height:900}});
   await context.addInitScript(lang=>localStorage.setItem('shnas_lang',lang),lang);
   const page=await context.newPage();const errors=[];page.on('pageerror',error=>errors.push(error.message));
   await page.goto(fixture.url);
   await page.locator('#auth-user').fill(fixture.account.username);
   await page.locator('#auth-pass').fill(fixture.account.password);
   await page.locator('form button[type=submit]').click();
   await page.locator('nav[aria-label=Primary]').waitFor();
   const own=guest(make);
   const state=await (await page.request.get(fixture.url+'/api/operations/'+own.id)).json();
   if(state.status!=='interrupted'||!state.needs_review)throw Error('Crashed fixture did not require review');
   const denied=await page.request.post(fixture.url+'/api/services/unit/smbd.service/start',{headers:{'X-Requested-With':'SelfHostNAS'},data:{}});
   if(denied.status()!==409||(await denied.json()).code!=='operation_review_required')throw Error('Sensitive change was not blocked pending review');
   const label=lang==='fa'?'بررسی عملیات نیمه‌تمام':'Review interrupted operation';
   const button=page.getByRole('button',{name:label,exact:true});
   await button.waitFor({timeout:15000});await button.click();
   const modal=page.getByRole('dialog',{name:label,exact:true});
   const allow=modal.getByRole('button',{name:lang==='fa'?'ثبت بررسی و اجازه ادامه':'Record review and allow new work',exact:true});
   if(!await allow.isDisabled())throw Error('Review was accepted without acknowledgement');
   await modal.getByRole('button',{name:lang==='fa'?'انصراف':'Cancel',exact:true}).click();
   if(!(await (await page.request.get(fixture.url+'/api/operations/'+own.id)).json()).needs_review)throw Error('Cancelling the dialog silently acknowledged review');
   await button.click();
   await modal.getByLabel(lang==='fa'?'اتصال دیسک‌ها و نتیجه عملیات قبلی را بررسی کردم':'I checked the disks and the previous operation\'s outcome',{exact:true}).check();
   const saved=page.waitForResponse(response=>response.url().endsWith('/api/operations/'+own.id+'/acknowledge')&&response.request().method()==='POST');
   await allow.click();
   if((await saved).status()!==200)throw Error('Owner review failed');
   const reviewed=await (await page.request.get(fixture.url+'/api/operations/'+own.id)).json();
   if(reviewed.status!=='interrupted'||reviewed.needs_review)throw Error('Review changed the failed operation into success or remained pending');
   const verified=guest(String.raw`
import hashlib,json,pathlib,subprocess,sys
sys.path.insert(0,'/home/ubuntu/nas-source/scripts')
from lab_guest_checks import require_disposable_vm
require_disposable_vm()
p=pathlib.Path('/home/ubuntu/previous-personal-files/personal-photo.txt')
print(json.dumps({'original_sha256':hashlib.sha256(p.read_bytes()).hexdigest(),'samba_active':subprocess.run(['systemctl','is-active','--quiet','smbd.service']).returncode==0}))
`);
   if(verified.original_sha256!==own.original_sha256||verified.samba_active!==own.samba_active)throw Error('Review changed source data or Samba activity');
   if(errors.length)throw Error('Repair-flow browser errors: '+JSON.stringify(errors));
   results.push({language:lang,metadata_only_worker_crash:true,change_blocked_until_review:true,unchecked_confirmation_disabled:true,cancel_keeps_review_pending:true,owner_acknowledgement_recorded:true,status_remains_interrupted:true,original_retained:true,no_automatic_writer_start:true,javascript_errors:errors});
   await context.close();
   console.log('PASS: actual owner repair/review flow ('+lang+')');
  }
  fs.writeFileSync(path.join(repo,'docs/validation/browser-repair.json'),JSON.stringify({passed:true,browser:browser.version(),profiles:results,production_data_used:false,limits:['Metadata-only crashed worker; this fixture performs no storage writes','Automated owner walkthrough, not a study with inexperienced human users']},null,2)+'\n');
 }finally{await browser.close();}
})().catch(error=>{console.error(error.message);process.exitCode=1;});
