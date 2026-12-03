/* Actual UI backup/recovery; owned VM and generated fixture credentials only. */
const {execFileSync}=require('node:child_process');
const {createRequire}=require('node:module');
const path=require('node:path');
const fs=require('node:fs');
const crypto=require('node:crypto');
const repo=path.resolve(__dirname,'..');
const {chromium}=createRequire(path.join(repo,'.nas-lab/tooling/package.json'))('playwright');
const python=path.join(repo,'.venv/Scripts/python.exe');
const fixture=JSON.parse(execFileSync(python,['-c',`
import sys,json
sys.path.insert(0,'scripts')
import vm_lab as lab
v=lab.state(); lab.ssh(v,'sudo systemctl stop smbd.service')
account=json.loads(lab.ssh(v,'sudo cat /var/lib/nas-lab-tests/test-account.json').stdout)
print(json.dumps({'url':'http://127.0.0.1:'+str(v['http_port']),'account':account}))
`],{cwd:repo,encoding:'utf8'}));

(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true,timeout:60000});
 const passphrase=crypto.randomBytes(24).toString('base64url');
 const name='Browser-Encrypted-'+Date.now();
 const errors=[];
 try {
  const context=await browser.newContext({viewport:{width:1440,height:1000}});
  await context.addInitScript(()=>localStorage.setItem('shnas_lang','en'));
  const page=await context.newPage();
  page.on('pageerror',error=>errors.push(error.message));
  await page.goto(fixture.url);
  await page.locator('#auth-user').fill(fixture.account.username);
  await page.locator('#auth-pass').fill(fixture.account.password);
  await page.locator('form button[type=submit]').click();
  await page.locator('nav[aria-label=Primary]').getByRole('button',{name:'Backups',exact:true}).click();
  await page.locator('summary').filter({hasText:'External backup and recovery'}).click();
  const section=page.locator('section').filter({has:page.getByRole('heading',{name:'External backup and recovery',exact:true})});
  await section.getByText('Encrypted backup; recovery requires the passphrase',{exact:true}).waitFor();
  if(!await section.getByLabel('Encrypted backup; recovery requires the passphrase',{exact:true}).isChecked())throw Error('Encrypted backup is not the default');
  async function choose(button,folder){
   await section.getByRole('button',{name:button,exact:true}).click();
   const dialog=page.getByRole('dialog',{name:'Choose folder',exact:true});
   const loaded=page.waitForResponse(r=>r.url().includes('/api/storage/folders?')&&r.url().includes(encodeURIComponent('/mnt/nas-lab-backup'))&&r.status()===200);
   await dialog.getByLabel('Storage location').selectOption('/mnt/nas-lab-backup');
   await loaded;
   if(folder){
    const opened=page.waitForResponse(r=>r.url().includes('/api/storage/folders?')&&r.url().includes(folder)&&r.status()===200);
    await dialog.getByRole('button',{name:folder,exact:true}).click(); await opened;
   }
   await dialog.getByRole('button',{name:'Use this folder',exact:true}).click();
  }
  await choose('Choose destination');
  console.log('Encrypted UI destination selected');
  await section.getByLabel('New folder name',{exact:true}).fill(name);
  await section.getByRole('button',{name:'Check size and readiness',exact:true}).click();
  const create=section.getByRole('button',{name:'Create external backup',exact:true});
  await create.waitFor();
  if(!await create.isDisabled())throw Error('Missing passphrase/key acknowledgement did not block start');
  await section.getByLabel('Backup passphrase; at least 12 characters',{exact:true}).fill(passphrase);
  await section.getByLabel('Repeat backup passphrase',{exact:true}).fill('mismatched fixture password');
  if(!await create.isDisabled())throw Error('Mismatched backup passphrases did not block start');
  await section.getByLabel('Repeat backup passphrase',{exact:true}).fill(passphrase);
  await section.getByLabel('I will keep the passphrase safely outside this NAS; recovery is impossible without it.',{exact:true}).check();
  async function confirmAndWait(button,title){
   await button.click();
   const modal=page.getByRole('dialog',{name:title,exact:true});
   await modal.getByLabel('I understand the note above and confirm',{exact:true}).check();
   const started=page.waitForResponse(r=>r.url().endsWith('/api/backups/external/start')&&r.request().method()==='POST');
   started.catch(()=>{});
   if(await modal.getByRole('button',{name:'Start',exact:true}).isDisabled())throw Error('Final confirmation remained disabled');
   await modal.getByRole('button',{name:'Start',exact:true}).click();
   const response=await started;
   if(response.status()!==200)throw Error('Encrypted UI operation did not start ('+response.status()+')');
   const {operation_id}=await response.json();
   console.log('Encrypted UI operation started: '+title);
   const deadline=Date.now()+180000;
   while(Date.now()<deadline){
    const operation=await (await page.request.get(fixture.url+'/api/operations/'+operation_id)).json();
    if(operation.status!=='running'){
     if(operation.status!=='succeeded'||!operation.result?.verified||!operation.result?.encrypted)throw Error('Encrypted UI operation was not confirmed');
     return operation.result;
    }
    await page.waitForTimeout(1000);
   }
   throw Error('Encrypted UI operation timed out');
  }
  await confirmAndWait(create,'Confirm external backup');
  console.log('Encrypted UI backup verified');
  await section.getByText('External backup created and file contents verified.',{exact:true}).waitFor({timeout:15000});
  if(await section.getByLabel('Backup passphrase; at least 12 characters',{exact:true}).inputValue())throw Error('Backup passphrase remained in the UI after start');
  if(await page.evaluate(secret=>Object.values(localStorage).some(value=>value.includes(secret)),passphrase))throw Error('Backup passphrase was persisted in browser local storage');
  await section.getByLabel('Recover an existing backup',{exact:true}).check();
  await choose('Choose backup folder',name);
  await section.getByLabel('New folder name',{exact:true}).fill('Browser-Recovered-'+Date.now());
  await section.getByLabel('Backup passphrase; at least 12 characters',{exact:true}).fill(passphrase);
  await section.getByRole('button',{name:'Check size and readiness',exact:true}).click();
  const stage=section.getByRole('button',{name:'Stage recovery',exact:true});
  await stage.waitFor();
  const recovered=await confirmAndWait(stage,'Confirm staged recovery');
  if(!recovered.staged_only||recovered.live_configuration_changed)throw Error('Recovery did not preserve the live configuration');
  // Let the server accept an actual new backup, then drop only its response.
  // The UI must expose uncertainty, close confirmation, discard the stale
  // preview and avoid automatically starting a duplicate operation.
  await section.getByLabel('Recover an existing backup',{exact:true}).uncheck();
  await section.getByLabel('New folder name',{exact:true}).fill('Browser-Lost-Response-'+Date.now());
  await section.getByRole('button',{name:'Check size and readiness',exact:true}).click();
  await create.waitFor();
  await section.getByLabel('Backup passphrase; at least 12 characters',{exact:true}).fill(passphrase);
  await section.getByLabel('Repeat backup passphrase',{exact:true}).fill(passphrase);
  await section.getByLabel('I will keep the passphrase safely outside this NAS; recovery is impossible without it.',{exact:true}).check();
  let lostId='',submissions=0;
  await page.route('**/api/backups/external/start',async route=>{
   if(route.request().method()!=='POST')return route.continue();
   submissions++;
   const result=await route.fetch();
   if(result.status()!==200)throw Error('Lost-response fixture did not start a real operation');
   lostId=(await result.json()).operation_id;
   await route.abort('failed');
  });
  await create.click();
  const lostModal=page.getByRole('dialog',{name:'Confirm external backup',exact:true});
  await lostModal.getByLabel('I understand the note above and confirm',{exact:true}).check();
  await lostModal.getByRole('button',{name:'Start',exact:true}).click();
  await section.getByRole('alert').filter({hasText:'Check operation status and history before trying again.'}).waitFor({timeout:30000});
  if(await lostModal.isVisible())throw Error('Uncertain outcome remained hidden behind confirmation');
  if(await create.isVisible())throw Error('An uncertain result left the old preview ready for resubmission');
  if(await section.getByLabel('Backup passphrase; at least 12 characters',{exact:true}).inputValue())throw Error('Uncertain outcome retained the passphrase in the form');
  const lostDeadline=Date.now()+180000;
  let lostCompleted=false;
  while(lostId&&Date.now()<lostDeadline){
   const operation=await (await page.request.get(fixture.url+'/api/operations/'+lostId)).json();
   if(operation.status!=='running'){
    if(operation.status!=='succeeded'||!operation.result?.verified)throw Error('Server operation did not safely finish after its response was dropped');
    lostCompleted=true;break;
   }
   await page.waitForTimeout(1000);
  }
  if(!lostCompleted||submissions!==1)throw Error('Lost-response outcome was missing or submitted more than once');
  await page.unroute('**/api/backups/external/start');
  console.log('PASS: real accepted backup with lost response; visible guidance and no duplicate submission');
  if(errors.length)throw Error('Browser JavaScript errors');
  fs.writeFileSync(path.join(repo,'docs/validation/browser-encrypted.json'),JSON.stringify({passed:true,browser:browser.version(),
   encrypted_default:true,missing_and_mismatched_passphrases_blocked:true,separate_key_acknowledgement:true,
   real_ui_backup_and_staged_recovery:true,password_cleared_and_not_in_local_storage:true,
   accepted_backup_with_lost_response:{server_finished_verified:true,uncertainty_visible:true,confirmation_closed:true,old_preview_discarded:true,password_cleared:true,submissions},javascript_errors:errors,
   production_data_used:false,limitations:['Synthetic files in the owned Ubuntu VM only; not complete mobile/accessibility or real-library coverage']},null,2)+'\n');
  console.log('PASS: actual UI encrypted backup, input safeguards and staged recovery');
 }catch(error){
  const folder=path.join(repo,'.nas-lab/browser-proof');fs.mkdirSync(folder,{recursive:true});
  for(const context of browser.contexts())for(const page of context.pages())await page.screenshot({path:path.join(folder,'encrypted-failure.png'),fullPage:true}).catch(()=>{});
  throw error;
 }finally{await browser.close();}
})().catch(error=>{console.error(error.message);process.exitCode=1;});
