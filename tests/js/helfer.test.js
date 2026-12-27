// Fehlt, was die Referenz baut, nennt die Meldung den Befehl und den Grund.
import test from 'node:test';
import assert from 'node:assert/strict';
import { spawnSync } from 'node:child_process';
import { pathToFileURL } from 'node:url';
import path from 'node:path';
import { WURZEL } from './helfer.js';

test('ohne uv steht in der Meldung, welcher Befehl fehlt', () => {
  const helfer = pathToFileURL(path.join(WURZEL, 'tests', 'js', 'helfer.js')).href;
  const code = `const { referenz } = await import(${JSON.stringify(helfer)}); try { referenz(); } catch (e) { console.log(e.message); }`;
  const env = Object.fromEntries(Object.entries(process.env).filter(([k]) => k.toUpperCase() !== 'PATH'));
  const r = spawnSync(process.execPath, ['--input-type=module', '-e', code], { env: { ...env, PATH: path.join(WURZEL, 'docs') }, encoding: 'utf8' });
  assert.match(r.stdout, /uv run python tests\/oberflaeche\/referenz_bauen\.py/);
  assert.doesNotMatch(r.stdout, /undefined|null/);
});
