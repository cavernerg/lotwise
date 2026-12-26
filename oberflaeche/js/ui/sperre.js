// „Nur lesen“ (keine Verbindung, Anmeldung abgelaufen): jede ändernde Bedienung ([data-schreibt]) ist gesperrt, für Maus, Finger,
// Tastatur und Vorleseprogramm. Sie bleibt erreichbar und meldet sich als gesperrt (aria-disabled); ein Versuch sagt, warum nichts
// geschieht. Was hier durchrutscht, hält api.js auf; der Server lehnt ohne Anmeldung ohnehin ab.
const SCHREIBT = '[data-schreibt]';
let gesperrt = false, sagen = () => {};
export const nurLesen = () => gesperrt;

const kennzeichnen = n => {
  if (gesperrt && n.getAttribute('aria-disabled') !== 'true') { n.setAttribute('aria-disabled', 'true'); n.dataset.gesperrt = ''; }
  else if (!gesperrt && 'gesperrt' in n.dataset) { n.removeAttribute('aria-disabled'); delete n.dataset.gesperrt; }
};
const alle = wurzel => { if (wurzel.matches && wurzel.matches(SCHREIBT)) kennzeichnen(wurzel); for (const n of wurzel.querySelectorAll(SCHREIBT)) kennzeichnen(n); };
// Was während der Sperre neu gezeichnet wird, ist sofort mit gesperrt
const wache = typeof document === 'undefined' ? null : new MutationObserver(l => { for (const m of l) for (const n of m.addedNodes) if (n.nodeType === 1) alle(n); });

export function sperren(an, beiVersuch) {
  sagen = beiVersuch || sagen;
  if (an === gesperrt) return;
  gesperrt = an;
  document.body.classList.toggle('nur-lesen', an);
  alle(document.body);
  if (an) wache.observe(document.body, { childList: true, subtree: true }); else wache.disconnect();
}
const halt = (e, melden = true) => { e.preventDefault(); e.stopImmediatePropagation(); if (melden) sagen(); };
const ziel = e => e.target instanceof Element && e.target.closest(SCHREIBT);
if (wache) addEventListener('click', e => { if (gesperrt && ziel(e)) halt(e); }, true);           // auch Enter und Leertaste auf Knöpfen, Enter in Feldern
if (wache) addEventListener('keydown', e => {
  const z = gesperrt && ziel(e);
  if (z && !['Tab', 'Escape'].includes(e.key) && (z.tagName === 'SELECT' || e.key === 'Enter' || e.key === ' ')) halt(e);
}, true);
if (wache) addEventListener('mousedown', e => { const z = gesperrt && ziel(e); if (z && z.tagName === 'SELECT') halt(e); }, true);
if (wache) addEventListener('submit', e => { if (gesperrt && (e.target.matches(SCHREIBT) || e.target.querySelector('button' + SCHREIBT + ':not([type=button])'))) halt(e); }, true);
if (wache) addEventListener('drop', e => { if (gesperrt && e.dataTransfer && [...e.dataTransfer.types].includes('Files')) { document.querySelector('.drueber')?.classList.remove('drueber'); halt(e); } }, true);
