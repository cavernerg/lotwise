// Darstellung hell/dunkel/System, „Beträge verbergen“ und die ausgeblendete neue Version; nur diese Einstellungen liegen dauerhaft im Browser, nie Daten.
import { VERBORGEN } from './format.js';

const SCHLUESSEL = 'lotwise.thema', VERBERGEN = 'lotwise.verborgen';
export const THEMA = { wert: 'system' };
try { THEMA.wert = localStorage.getItem(SCHLUESSEL) || 'system'; } catch (e) { /* ohne Speicher */ }
export function themaSetzen(t = THEMA.wert) {
  THEMA.wert = t;
  const r = document.documentElement;
  if (t === 'hell') r.setAttribute('data-theme', 'light'); else if (t === 'dunkel') r.setAttribute('data-theme', 'dark'); else r.removeAttribute('data-theme');
  try { localStorage.setItem(SCHLUESSEL, t); } catch (e) { /* egal */ }
}
// Was gerade gilt: die eigene Wahl, sonst das Gerät
export const geraetDunkel = () => matchMedia('(prefers-color-scheme: dark)');
export const ansicht = () => THEMA.wert !== 'system' ? THEMA.wert : geraetDunkel().matches ? 'dunkel' : 'hell';

// Hinweis auf eine neue Version: Ausgeblendet ist genau eine; kommt eine noch neuere, steht er wieder da
const VERSION = 'lotwise.version.weg';
let versionWeg = '';
try { versionWeg = localStorage.getItem(VERSION) || ''; } catch (e) { /* ohne Speicher */ }
export const versionAusgeblendet = v => versionWeg === v;
export function versionAusblenden(v) {
  versionWeg = v;
  try { localStorage.setItem(VERSION, v); } catch (e) { /* ohne Speicher: bis zum Neuladen */ }
}

// Beim Laden gelesen, bevor irgendetwas gezeichnet wird: wer bei geteiltem Bildschirm neu lädt, sieht keine Zahl
export function verbergenSetzen(an) {
  VERBORGEN.an = !!an;
  if (typeof document !== 'undefined') document.body.classList.toggle('verborgen', VERBORGEN.an);
  try { localStorage.setItem(VERBERGEN, VERBORGEN.an ? '1' : '0'); } catch (e) { /* ohne Speicher: bis zum Neuladen */ }
}
try { VERBORGEN.an = localStorage.getItem(VERBERGEN) === '1'; } catch (e) { /* ohne Speicher */ }
if (typeof document !== 'undefined' && document.body) document.body.classList.toggle('verborgen', VERBORGEN.an);
