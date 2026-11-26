import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import ts from 'typescript';

const source = await readFile(new URL('../src/pages/settings/types.ts', import.meta.url), 'utf8');
const compiled = ts.transpileModule(source, {
  compilerOptions: { target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.ESNext },
}).outputText;
const { hasModuleRuntimeChanges } = await import(
  'data:text/javascript;base64,' + Buffer.from(compiled).toString('base64')
);

const makeModules = () => ({
  immich: { enabled: true, port: 2283, ml_enabled: true, memory_limit_mb: 0 },
  filebrowser: {
    enabled: true,
    base_path: '/files',
    backend_port: 8085,
    webdav_source: 'CloudData',
    hide_system_dirs: true,
  },
  samba: {
    enabled: true,
    shares: [{ name: 'CloudData', path: '/mnt/pool/CloudData', description: 'Main files' }],
  },
  mirror_backup: { enabled: true, include_pc_data: false },
  caddy_https: false,
});

test('hasModuleRuntimeChanges returns false when runtime module configuration is unchanged', () => {
  const prev = makeModules();
  const next = makeModules();
  assert.equal(hasModuleRuntimeChanges(prev, next), false);
});

test('hasModuleRuntimeChanges ignores undefined vs default values matching initial state', () => {
  const prev = makeModules();
  const next = {
    immich: { enabled: true, port: 2283 },
    filebrowser: { enabled: true, base_path: ' /files ', backend_port: 8085, webdav_source: 'CloudData ' },
    samba: {
      enabled: true,
      shares: [{ name: 'CloudData', path: '/mnt/pool/CloudData', description: 'Main files' }],
    },
    mirror_backup: { enabled: true, include_pc_data: false },
  };
  assert.equal(hasModuleRuntimeChanges(prev, next), false);
});

test('hasModuleRuntimeChanges detects changes across immich, filebrowser, samba, mirror_backup, and caddy_https', () => {
  const cases = [
    (m) => { m.immich.enabled = false; },
    (m) => { m.immich.port = 2284; },
    (m) => { m.immich.ml_enabled = false; },
    (m) => { m.immich.memory_limit_mb = 2048; },
    (m) => { m.filebrowser.enabled = false; },
    (m) => { m.filebrowser.base_path = '/drive'; },
    (m) => { m.filebrowser.backend_port = 8086; },
    (m) => { m.filebrowser.webdav_source = 'PC_Data'; },
    (m) => { m.filebrowser.hide_system_dirs = false; },
    (m) => { m.samba.enabled = false; },
    (m) => { m.samba.shares[0].description = 'Updated'; },
    (m) => { m.mirror_backup.enabled = false; },
    (m) => { m.mirror_backup.include_pc_data = true; },
    (m) => { m.caddy_https = true; },
  ];
  const prev = makeModules();
  for (const mutate of cases) {
    const next = makeModules();
    mutate(next);
    assert.equal(hasModuleRuntimeChanges(prev, next), true);
  }
});
