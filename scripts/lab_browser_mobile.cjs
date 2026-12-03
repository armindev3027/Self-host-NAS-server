/* Mobile navigation/error visibility in the owned lab; no production access. */
const {execFileSync}=require('node:child_process');
const {createRequire}=require('node:module');
const fs=require('node:fs');
const path=require('node:path');
const repo=path.resolve(__dirname,'..');
const {chromium}=createRequire(path.join(repo,'.nas-lab/tooling/package.json'))('playwright');
const python=path.join(repo,'.venv/Scripts/python.exe');
const fixture=JSON.parse(execFileSync(python,['-c',`
import sys,json
sys.path.insert(0,'scripts')
import vm_lab as lab
v=lab.state()
account=json.loads(lab.ssh(v,'sudo cat /var/lib/nas-lab-tests/test-account.json').stdout)
print(json.dumps({'url':'http://127.0.0.1:'+str(v['http_port']),'account':account}))
`],{cwd:repo,encoding:'utf8'}));

(async()=>{
 const browser=await chromium.launch({channel:'msedge',headless:true,timeout:60000});
 const results=[];
 try{
  for(const lang of ['en','fa']){
   const context=await browser.newContext({viewport:{width:390,height:844},isMobile:true,hasTouch:true});
   await context.addInitScript(lang=>localStorage.setItem('shnas_lang',lang),lang);
   const page=await context.newPage();
   const errors=[];page.on('pageerror',error=>errors.push(error.message));
   await page.goto(fixture.url,{waitUntil:'domcontentloaded'});
   await page.locator('#auth-user').fill(fixture.account.username);
   await page.locator('#auth-pass').fill(fixture.account.password);
   await page.locator('form button[type=submit]').click();
   const menu=page.getByRole('button',{name:lang==='fa'?'منوی اصلی':'Navigation menu',exact:true});
   await menu.waitFor();
   const pages=lang==='fa'
    ? [['ذخیره‌سازی و SMART','/api/storage/overview'],['سرویس‌ها','/api/services/list'],['کاربران و اشتراک شبکه','/api/shares/overview'],['بکاپ و بازیابی','/api/backups/summary'],['تنظیمات','/api/settings/config'],['درباره و به‌روزرسانی','/api/services/hub-upgrade']]
    : [['Storage & SMART','/api/storage/overview'],['Services','/api/services/list'],['Users & Shares','/api/shares/overview'],['Backups','/api/backups/summary'],['Settings','/api/settings/config'],['About & updates','/api/services/hub-upgrade']];
   const visited=[];
   for(const [name,endpoint] of pages){
    await menu.click();
    if(await menu.getAttribute('aria-expanded')!=='true')throw Error('Mobile menu did not open');
    const loaded=page.waitForResponse(response=>response.url().endsWith(endpoint)&&response.status()===200,{timeout:60000});
    await page.locator('#hub-navigation').getByRole('button',{name,exact:true}).click();
    await loaded;await page.locator('main h1').waitFor();
    await page.waitForTimeout(200);
    if(await menu.getAttribute('aria-expanded')!=='false')throw Error('Navigation did not close the mobile menu');
    const sizes=await page.evaluate(()=>({page:document.documentElement.scrollWidth,viewport:innerWidth}));
    if(sizes.page>sizes.viewport+1)throw Error('Horizontal overflow on '+lang+' / '+name+': '+JSON.stringify(sizes));
    visited.push(name);
   }
   // A disconnected read is visible and actionable in the operations region.
   await page.route('**/api/operations',route=>route.abort('failed'));
   await page.getByRole('button',{name:lang==='fa'?/^گزارش عملیات/:/^Activity log/}).click();
   const region=page.getByRole('region',{name:lang==='fa'?'وضعیت عملیات':'Operation status',exact:true});
   await region.getByRole('alert').filter({hasText:lang==='fa'?'گزارش به‌روز نشد':'Could not refresh activity'}).waitFor({timeout:15000});
   await page.unroute('**/api/operations');
   const screenshots=path.join(repo,'.nas-lab/browser-proof');fs.mkdirSync(screenshots,{recursive:true});
   await page.screenshot({path:path.join(screenshots,'mobile-'+lang+'.png'),fullPage:true});
   if(errors.length)throw Error('Mobile JavaScript errors: '+JSON.stringify(errors));
   results.push({language:lang,viewport:{width:390,height:844},visited,no_horizontal_page_overflow:true,menu_opens_and_closes:true,disconnection_guidance_visible:true,javascript_errors:errors});
   await context.close();
   console.log('PASS: mobile navigation and disconnected-read guidance ('+lang+')');
  }
  fs.writeFileSync(path.join(repo,'docs/validation/browser-mobile.json'),JSON.stringify({passed:true,browser:browser.version(),profiles:results,production_data_used:false,limits:['Emulated touch viewport in desktop Edge, not a physical phone','Navigation and connection-error smoke checks only; not a full usability/accessibility assessment']},null,2)+'\n');
 }finally{await browser.close();}
})().catch(error=>{console.error(error.message);process.exitCode=1;});
