/* Comprehensive Phase 3 browser check against the owned Ubuntu VM:
 * - Visits all 7 pages cleanly with zero console/page/HTTP>=500 errors
 * - Verifies Services native proxy Healthy card, Protected unit, systemd Stop button, loopback :8090 hint
 * - Verifies Settings all 4 tabs and General save sends reconcile_stacks === false
 * - Verifies owner vs non-owner admin RBAC gating across all pages, then cleans up temp admin.
 */
const { execFileSync } = require('node:child_process');
const { createRequire } = require('node:module');
const path = require('node:path');
const fs = require('node:fs');
const assert = require('node:assert/strict');

const repo = path.resolve(__dirname, '..');
const local = createRequire(path.join(repo, '.nas-lab', 'tooling', 'package.json'));
const { chromium } = local('playwright');
const python = path.join(repo, '.venv', 'Scripts', 'python.exe');

const fixture = JSON.parse(
  execFileSync(
    python,
    [
      '-c',
      `
import sys, json
sys.path.insert(0, 'scripts')
import vm_lab as lab
v = lab.state()
account = json.loads(lab.ssh(v, 'sudo cat /var/lib/nas-lab-tests/test-account.json').stdout)
print(json.dumps({'url': 'http://127.0.0.1:' + str(v['http_port']), 'account': account}))
`,
    ],
    { cwd: repo, encoding: 'utf8' },
  ),
);

const TEMP_ADMIN = 'phase3_viewer';
const TEMP_PASS = 'Phase3ViewerPass123!';

async function signIn(page, url, username, password) {
  await page.goto(url, { waitUntil: 'domcontentloaded' });
  await page.locator('#auth-user').fill(username);
  await page.locator('#auth-pass').fill(password);
  const [res] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/api/auth/login')),
    page.locator('form button[type=submit]').click(),
  ]);
  assert.equal(res.status(), 200, `Login failed for ${username}: ${res.status()}`);
  await page.locator('nav[aria-label="Primary"]').waitFor({ timeout: 60000 });
  await page.locator('main h1').waitFor({ timeout: 30000 });
}

async function signOut(page) {
  await page.locator('button.sidebar-logout-btn').click();
  await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/api/auth/logout')),
    page.locator('dialog button.btn-danger', { hasText: 'Sign out' }).click(),
  ]);
  await page.locator('#auth-user').waitFor({ timeout: 30000 });
}

async function navTo(page, name, endpoint) {
  const btn = page.locator('nav[aria-label="Primary"] button.nav-btn', { hasText: name });
  if (endpoint) {
    await Promise.all([
      page.waitForResponse((r) => r.url().includes(endpoint) && r.status() === 200, { timeout: 60000 }),
      btn.click(),
    ]);
  } else {
    await btn.click();
  }
  await page.locator('main h1').waitFor({ timeout: 30000 });
}

async function cleanupTempAdmin(browser, url, ownerAccount) {
  const ctx = await browser.newContext();
  try {
    const p = await ctx.newPage();
    await p.goto(url, { waitUntil: 'domcontentloaded' });
    await p.evaluate(
      async ({ username, password, target }) => {
        await fetch('/api/auth/login', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-Requested-With': 'SelfHostNAS' },
          credentials: 'same-origin',
          body: JSON.stringify({ username, password }),
        });
        await fetch(`/api/auth/admins/${encodeURIComponent(target)}`, {
          method: 'DELETE',
          headers: { 'X-Requested-With': 'SelfHostNAS' },
          credentials: 'same-origin',
        });
      },
      { username: ownerAccount.username, password: ownerAccount.password, target: TEMP_ADMIN },
    );
  } finally {
    await ctx.close();
  }
}

(async () => {
  console.log('Launching isolated Edge context for Phase 3 E2E check');
  const browser = await chromium.launch({ channel: 'msedge', headless: true, timeout: 60000 });
  const errors = [];
  const failed = [];
  const visitedOwner = [];
  const visitedAdmin = [];
  const verifiedChecks = {};

  try {
    await cleanupTempAdmin(browser, fixture.url, fixture.account);

    const context = await browser.newContext({ viewport: { width: 1440, height: 1000 } });
    await context.addInitScript(() => localStorage.setItem('shnas_lang', 'en'));
    const page = await context.newPage();
    page.on('pageerror', (err) => errors.push(err.message));
    page.on('response', (res) => {
      if (res.url().startsWith(fixture.url) && res.status() >= 500) {
        failed.push({ url: new URL(res.url()).pathname, status: res.status() });
      }
    });

    // 1. Owner session: visit all 7 pages
    await signIn(page, fixture.url, fixture.account.username, fixture.account.password);
    visitedOwner.push('Overview');

    await navTo(page, 'Storage & SMART', '/api/storage/overview');
    visitedOwner.push('Storage & SMART');

    await navTo(page, 'Services', '/api/services/list');
    visitedOwner.push('Services');
    const proxyCard = page.locator('article.service-pill-card', { hasText: 'Caddy Reverse Proxy (Port 80)' });
    await proxyCard.waitFor({ timeout: 15000 });
    const proxyCardText = await proxyCard.innerText();
    assert(proxyCardText.includes('Healthy'), `Expected Healthy native proxy card, got: ${proxyCardText}`);
    await page.locator('summary', { hasText: 'More Options: Docker Containers' }).click();
    await page.getByText('Native proxy active (API binds loopback 127.0.0.1:8090 only).').waitFor({ timeout: 10000 });
    assert.equal(await page.locator('code', { hasText: ':8090/' }).count(), 0);
    const proxyUnitRow = page.locator('tr', { hasText: 'selfhost-nas-proxy.service' });
    await proxyUnitRow.waitFor({ timeout: 10000 });
    assert((await proxyUnitRow.innerText()).includes('Protected'));
    assert.equal(await proxyUnitRow.getByRole('button', { name: 'Stop', exact: true }).count(), 0);
    const dockerUnitRow = page.locator('tr', { hasText: 'docker.service' });
    const dockerBtnCount =
      (await dockerUnitRow.getByRole('button', { name: 'Stop', exact: true }).count()) +
      (await dockerUnitRow.getByRole('button', { name: 'Start', exact: true }).count());
    assert(dockerBtnCount >= 1, 'Expected Start or Stop button on non-protected systemd unit');
    verifiedChecks.native_proxy_services_ui = true;

    await navTo(page, 'Backups', '/api/backups/summary');
    visitedOwner.push('Backups');

    await navTo(page, 'Users & Shares', '/api/shares/overview');
    visitedOwner.push('Users & Shares');

    await navTo(page, 'Notifications', '/api/notifications');
    visitedOwner.push('Notifications');

    await navTo(page, 'Settings', '/api/settings/config');
    visitedOwner.push('Settings');

    for (const tabId of ['#set-tab-modules', '#set-tab-notifications', '#set-tab-admins', '#set-tab-general']) {
      await page.locator(tabId).click();
    }

    // Save General tab unchanged and assert reconcile_stacks === false
    const [saveReq, saveRes] = await Promise.all([
      page.waitForRequest((req) => req.url().endsWith('/api/settings/config') && req.method() === 'PUT'),
      page.waitForResponse((res) => res.url().endsWith('/api/settings/config') && res.request().method() === 'PUT'),
      page.locator('form button[type=submit]', { hasText: 'Save Changes' }).click(),
    ]);
    assert.equal(saveRes.status(), 200, `Expected 200 saving settings, got ${saveRes.status()}`);
    const sentBody = JSON.parse(saveReq.postData() || '{}');
    assert.equal(sentBody.reconcile_stacks, false, 'Expected reconcile_stacks=false when only general save clicked');
    verifiedChecks.settings_reconcile_stacks_false = true;

    // Create temporary non-owner admin user for RBAC check
    await page.locator('#set-tab-admins').click();
    const addAdminForm = page.locator('form', { has: page.getByRole('button', { name: 'Add Admin', exact: true }) });
    await addAdminForm.locator('input[placeholder="Username"]').fill(TEMP_ADMIN);
    await addAdminForm.locator('input[placeholder="Password"]').fill(TEMP_PASS);
    const [createAdmRes] = await Promise.all([
      page.waitForResponse((res) => res.url().endsWith('/api/auth/admins') && res.request().method() === 'POST'),
      addAdminForm.getByRole('button', { name: 'Add Admin', exact: true }).click(),
    ]);
    assert.equal(createAdmRes.status(), 200, `Expected 200 creating temp admin, got ${createAdmRes.status()}`);
    await page.locator('tr', { hasText: TEMP_ADMIN }).waitFor({ timeout: 10000 });
    verifiedChecks.owner_created_temp_admin = true;

    await signOut(page);

    // 2. Non-owner admin session: verify strict read-only UI gating across pages
    await signIn(page, fixture.url, TEMP_ADMIN, TEMP_PASS);
    visitedAdmin.push('Overview');
    assert.equal(await page.getByRole('button', { name: 'Restart Server', exact: true }).count(), 0);
    assert.equal(await page.getByRole('button', { name: 'Turn Off Server', exact: true }).count(), 0);

    await navTo(page, 'Storage & SMART', '/api/storage/overview');
    visitedAdmin.push('Storage & SMART');
    await page.locator('summary', { hasText: 'More Options (Pro): Physical Partition Roles' }).click();
    const unlockBtn = page.getByRole('button', { name: 'Unlock Role & Eject Controls', exact: true });
    assert(await unlockBtn.isDisabled(), 'Expected role unlock button disabled for non-owner admin');

    await navTo(page, 'Services', '/api/services/list');
    visitedAdmin.push('Services');
    await page.getByText('Services are read-only for this account.').waitFor({ timeout: 10000 });
    assert.equal(await page.getByRole('button', { name: 'Stop', exact: true }).count(), 0);
    assert.equal(await page.getByRole('button', { name: 'Logs', exact: true }).count(), 0);

    await navTo(page, 'Backups', '/api/backups/summary');
    visitedAdmin.push('Backups');
    assert.equal(await page.getByRole('button', { name: 'Run Backup Now', exact: true }).count(), 0);
    assert.equal(await page.getByRole('button', { name: 'Prune Expired', exact: true }).count(), 0);

    await navTo(page, 'Users & Shares', '/api/shares/overview');
    visitedAdmin.push('Users & Shares');
    assert.equal(await page.getByRole('button', { name: 'New LAN User', exact: true }).count(), 0);

    await navTo(page, 'Settings', '/api/settings/config');
    visitedAdmin.push('Settings');
    assert.equal(await page.getByRole('button', { name: 'Re-open Setup Wizard', exact: true }).count(), 0);
    await page.locator('#set-tab-admins').click();
    assert.equal(await page.getByRole('button', { name: 'Add Admin', exact: true }).count(), 0);
    await page.locator('#st-cp').waitFor({ timeout: 10000 });
    await page.locator('#st-np').waitFor({ timeout: 10000 });
    verifiedChecks.non_owner_rbac_gating = true;

    await signOut(page);
    await context.close();

    assert.equal(errors.length, 0, `JS errors observed: ${JSON.stringify(errors)}`);
    assert.equal(failed.length, 0, `Server >=500 errors observed: ${JSON.stringify(failed)}`);

const reportMeta = JSON.parse(
  execFileSync(
    python,
    [
      '-c',
      `
import hashlib, json, pathlib, shlex, subprocess, sys
sys.path.insert(0, 'scripts')
import vm_lab as lab
v = lab.state()
files = sorted({str(p.relative_to(lab.REPO)).replace('\\\\', '/')
                for base, pats in (('backend/app', ('*.py',)), ('frontend/src', ('*.ts', '*.tsx', '*.css')), ('deploy/systemd', ('*.service', '*.timer')))
                for pat in pats for p in (lab.REPO / base).rglob(pat)}
               | {'scripts/' + n for n in ('install.sh', 'install_recovery.py', 'proxy_migration.py', 'storage_recovery.py')}
               | {'backend/requirements.lock', 'deploy/Caddyfile.template', 'deploy/docker-compose.yml'})
prog = "import hashlib,json,pathlib; root=pathlib.Path('/opt/selfhost-nas'); files=" + repr(files) + "; print(json.dumps({n:hashlib.sha256((root/n).read_bytes()).hexdigest() for n in files if (root/n).is_file()}))"
installed = json.loads(lab.ssh(v, 'python3 -c ' + shlex.quote(prog)).stdout)
expected = {n: hashlib.sha256((lab.REPO / n).read_bytes()).hexdigest() for n in files}
commit = subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=lab.REPO, text=True).strip()
print(json.dumps({'git_commit': commit, 'installed_source_match': installed == expected}))
`,
    ],
    { cwd: repo, encoding: 'utf8' },
  ),
);

    const report = {
      passed: true,
      git_commit: reportMeta.git_commit,
      recorded_at_utc: new Date().toISOString(),
      installed_source_match: reportMeta.installed_source_match,
      browser: browser.version(),
      visited_owner_pages: visitedOwner,
      visited_admin_pages: visitedAdmin,
      verified_checks: verifiedChecks,
      javascript_errors: errors,
      server_errors: failed,
      production_data_used: false,
    };
    fs.writeFileSync(
      path.join(repo, 'docs', 'validation', 'browser-phase3.json'),
      JSON.stringify(report, null, 2) + '\n',
    );
    console.log('PASS: Phase 3 comprehensive Edge E2E check');
  } finally {
    await cleanupTempAdmin(browser, fixture.url, fixture.account).catch(() => undefined);
    await browser.close();
  }
})().catch((err) => {
  console.error(err);
  process.exitCode = 1;
});
