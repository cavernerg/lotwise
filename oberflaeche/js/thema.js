// Darstellung hell/dunkel/System und „Beträge verbergen“; nur diese Einstellungen liegen dauerhaft im Browser, nie Daten.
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

// Beim Laden gelesen, bevor irgendetwas gezeichnet wird: wer bei geteiltem Bildschirm neu lädt, sieht keine Zahl
export function verbergenSetzen(an) {
  VERBORGEN.an = !!an;
  if (typeof document !== 'undefined') document.body.classList.toggle('verborgen', VERBORGEN.an);
  try { localStorage.setItem(VERBERGEN, VERBORGEN.an ? '1' : '0'); } catch (e) { /* ohne Speicher: bis zum Neuladen */ }
}
try { VERBORGEN.an = localStorage.getItem(VERBERGEN) === '1'; } catch (e) { /* ohne Speicher */ }
if (typeof document !== 'undefined' && document.body) document.body.classList.toggle('verborgen', VERBORGEN.an);
