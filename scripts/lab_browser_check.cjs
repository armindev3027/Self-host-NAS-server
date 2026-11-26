/* Smoke-test only the owned Ubuntu VM, using a fresh headless Edge context. */
const {execFileSync} = require('node:child_process');
const {createRequire} = require('node:module');
const path = require('node:path');
const fs = require('node:fs');
const repo = path.resolve(__dirname, '..');
const local = createRequire(path.join(repo, '.nas-lab', 'tooling', 'package.json'));
const {chromium} = local('playwright');
const label = process.argv[2] || 'healthy';
if (!['healthy', 'missing-disk','debian-healthy'].includes(label)) throw new Error('Unknown lab scenario');
const python = path.join(repo, '.venv', 'Scripts', 'python.exe');
const fixture = JSON.parse(execFileSync(python, ['-c', `
import sys,json
sys.path.insert(0,'scripts')
import vm_lab as lab
${label === 'debian-healthy' ? 'import debian_lab as deb; lab=deb.lab' : ''}
v=lab.state()
account=json.loads(lab.ssh(v,'sudo cat /var/lib/nas-lab-tests/test-account.json').stdout)
print(json.dumps({'url':'http://127.0.0.1:'+str(v['http_port']),'account':account}))
`], {cwd:repo, encoding:'utf8'}));

(async()=>{
  console.log('Launching isolated browser context ('+label+')');
  const browser = await chromium.launch({channel:'msedge', headless:true,timeout:60000});
  const errors = [], failed = [], visited = [];
  try {
    const context = await browser.newContext({viewport:{width:1440,height:1000}});
    await context.addInitScript(()=>localStorage.setItem('shnas_lang','en'));
    const page = await context.newPage();
    page.on('pageerror', error=>errors.push(error.message));
    page.on('response', response=>{
      if(response.url().startsWith(fixture.url) && response.status()>=500)
        failed.push({url:new URL(response.url()).pathname,status:response.status()});
    });
    await page.goto(fixture.url, {waitUntil:'domcontentloaded'});
    console.log('Lab login page loaded');
    await page.locator('#auth-user').fill(fixture.account.username);
    await page.locator('#auth-pass').fill(fixture.account.password);
    const login = page.waitForResponse(response=>response.url().endsWith('/api/auth/login'));
    await page.locator('form button[type=submit]').click();
    const response = await login;
    if(response.status()!==200) throw new Error('Browser login failed ('+response.status()+'): '+(await response.text()).slice(0,400));
    await page.locator('nav[aria-label="Primary"]').waitFor({timeout:60000});
    console.log('Lab owner authenticated in browser');
    for (const [name, endpoint] of [['Storage & SMART','/api/storage/overview'],['Services','/api/services/list'],['Users & Shares','/api/shares/overview'],['Overview','/api/system/overview']]) {
      const loaded = page.waitForResponse(response=>response.url().endsWith(endpoint) && response.status()===200,{timeout:60000});
      await page.locator('nav[aria-label="Primary"]').getByRole('button',{name,exact:true}).click();
      await loaded;
      await page.locator('main h1').waitFor({timeout:30000});
      visited.push(name);
    }
    const screenshots = path.join(repo,'.nas-lab','browser-proof');
    fs.mkdirSync(screenshots,{recursive:true});
    await page.screenshot({path:path.join(screenshots,label+'.png'),fullPage:true});
    if(errors.length || failed.length) throw new Error('Browser errors: '+JSON.stringify({errors,failed}));
    const report={passed:true,scenario:label,browser:browser.version(),fresh_profile:true,
      real_ui_login:true,navigation:visited,javascript_errors:errors,server_errors:failed,
      production_data_used:false,limitations:['Desktop Edge smoke check only; not full accessibility or mobile end-to-end coverage']};
    fs.writeFileSync(path.join(repo,'docs','validation','browser-'+label+'.json'),JSON.stringify(report,null,2)+'\n');
    console.log('PASS: browser login and navigation ('+label+')');
  } finally { await browser.close(); }
})().catch(error=>{console.error(error.message);process.exitCode=1;});
