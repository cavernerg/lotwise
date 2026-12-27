// Gemeinsames für die Tests der Oberfläche: Pfade und die Referenz aus dem Musterdepot (einmal je Lauf erzeugt).
import { spawnSync } from 'node:child_process';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

export const WURZEL = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..', '..');
export const OBERFLAECHE = path.join(WURZEL, 'oberflaeche');

let ref = null;
// depot_<folge>.json (GET /api/depot) und referenz.json aus tests/oberflaeche/referenz_bauen.py (Python, unabhängig gerechnet)
export function referenz() {
  if (ref) return ref;
  const ziel = fs.mkdtempSync(path.join(os.tmpdir(), 'lotwise-js-'));
  const r = spawnSync('uv', ['run', 'python', 'tests/oberflaeche/referenz_bauen.py', ziel], { cwd: WURZEL, encoding: 'utf8', shell: process.platform === 'win32' });
  if (r.status !== 0) throw new Error(`„uv run python tests/oberflaeche/referenz_bauen.py“ ging nicht: ${r.error ? (r.error.code === 'ENOENT' ? 'Der Befehl uv fehlt.' : r.error.message) : r.stderr || `Ende mit ${r.signal || r.status}`}`);
  const lies = n => JSON.parse(fs.readFileSync(path.join(ziel, n), 'utf8'));
  ref = { fifo: lies('depot_fifo.json'), lifo: lies('depot_lifo.json'), anteilig: lies('depot_anteilig.json'), soll: lies('referenz.json') };
  fs.rmSync(ziel, { recursive: true, force: true });
  return ref;
}
