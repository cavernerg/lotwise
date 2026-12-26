// „Beträge verbergen“: Exporte, die CSV der Käufe und der Umsätze und die Originale der Belege enthalten echte Beträge. Ist der Schalter an,
// fragt ein eigenes kleines Fenster (#nachfrage, auch über einem offenen Fenster), bevor eine solche Datei geöffnet wird.
import { liste } from '../daten.js';
import { $, el } from '../dom.js';
import { VERBORGEN } from '../format.js';
import { mit } from '../laden.js';
import { T } from '../texte.js';

// weiter(): die Datei öffnen; name: wie sie heißt (oder ein Versprechen darauf)
export async function nachfragen(weiter, name) {
  if (!VERBORGEN.an) { weiter(); return; }
  const gegenstand = await name;
  await mit('aktionen', m => { m.rueckfrage({ frage: T.nachfrage.titel, gegenstand, folge: T.nachfrage.folge, zurueck: T.nachfrage.zurueck, tat: T.nachfrage.ja, wartet: T.wartet.oeffnen,
    dlg: $('nachfrage'), neu: false, tun: async () => { weiter(); } }); });
}
// Name der Datei hinter einem Link: beim Original eines Belegs nennt ihn der Server, sonst steht er in der Adresse
async function dateiName(href) {
  const pfad = href.split('?')[0], nr = (/^\/api\/dokumente\/(\d+)\//.exec(pfad) || [])[1];
  if (!nr) return pfad.split('/').pop();
  try { return (await liste('/api/dokumente/' + nr)).dokument.dateiname; } catch (e) { return T.belege.belegNr(nr); }
}
const MIT_BETRAEGEN = /^\/api\/(dokumente\/\d+\/datei|export\/|bewegungen\.csv)/;
const link = e => VERBORGEN.an && e.target instanceof Element ? e.target.closest('a[href]') : null;
function abfangen(e) {
  const a = link(e);
  if (!a || e.button > 1 || !MIT_BETRAEGEN.test(a.getAttribute('href')) || a.dataset.bestaetigt) return;
  e.preventDefault(); e.stopPropagation();
  nachfragen(() => {   // derselbe Link noch einmal, ohne Frage
    const n = el('a', { href: a.getAttribute('href'), target: a.target || null, rel: a.rel || null, download: a.hasAttribute('download') ? a.download : null, class: 'vh', 'data-bestaetigt': '1' });
    document.body.append(n); n.click(); n.remove();
  }, dateiName(a.getAttribute('href')));
}
export function dateiSchutz() {
  document.addEventListener('click', abfangen, true);
  document.addEventListener('auxclick', abfangen, true);
}
