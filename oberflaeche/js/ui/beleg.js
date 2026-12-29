// Weg zum Beleg, überall gleich: ein echter Verweis auf die Datei, in einem neuen Tab. Bei verborgenen Beträgen fragt dateischutz.js
// vorher; es erkennt die Adresse. Fehlt der Beleg: das gelbe Wort, daneben „Beleg anhängen“.
import { el } from '../dom.js';
import { datum } from '../format.js';
import { kommtNicht } from '../rechnen.js';
import { T } from '../texte.js';
import { waehlen } from './ablage.js';
import { adresse } from '../zustand.js';
import { knopf } from './bausteine.js';
import { schmal } from './breite.js';
import { erklAn } from './erklaerung.js';

// beleg: Nummer des Dokuments oder 'dok/<nr>' wie an den Buchungen; alles andere hat keine Datei
export const belegAdresse = beleg => { const m = /^(?:dok\/)?(\d+)$/.exec(beleg ?? ''); return m ? `/api/dokumente/${m[1]}/datei` : null; };
// spalte: in einer Spalte „Beleg“ genügt am Handy das Wort „Beleg“. papier und tag (oder von: ein fertiger Name) hört das Vorleseprogramm dazu.
// text nur, wo der Verweis selbst der Name der Datei ist.
export function belegWeg(beleg, { spalte = false, papier = '', tag = '', von = [papier, tag && datum(tag)].filter(Boolean).join(', '), text = spalte && schmal() ? T.beleg.kurz : T.beleg.ansehen, ...props } = {}) {
  const href = belegAdresse(beleg);
  return href ? el('a', { href, target: '_blank', rel: 'noopener', 'aria-label': von ? `${text}, ${von}` : null, ...props }, text) : null;
}
export const belegAnhaengen = (art = '') => knopf(T.beleg.anhaengen, { 'data-schreibt': '', onclick: () => waehlen() }, art);
// Das Gelbe an einer zugeklappten Kachel, in der n Belege fehlen (rechnen.js belegeOhne), mit seinem Weg; ohne einen: null
export const belegeFehlen = n => n ? [el('mark', null, T.beleg.fehlen(n)), ' ', belegAnhaengen('leise mini')] : null;
// ohne Beleg: gelb, solange er fehlt; hat der Nutzer vermerkt, dass keiner kommt, nur das Wort
export const belegWort = x => kommtNicht(x) ? T.beleg.keiner : el('mark', null, T.beleg.fehlt);
// Von selbst aus dem Kontoauszug eingetragen, ohne Abrechnung: Der Verweis führt zu ihrer erledigten Frage, dort nimmt man sie zurück
export const selbstAdresse = frage => adresse('belege', '', { t: 'erledigt', pa: 'selbst', p: frage ? String(frage) : '', b: '', k: '' });
export const selbstWeg = x => x.selbst_gebucht ? erklAn(el('a', { href: selbstAdresse(x.selbst_gebucht), class: 'selbst-weg' }, T.beleg.selbst), T.beleg.selbstErkl) : null;
// Beleg einer Buchung x: der Weg, oder dass er fehlt und wie man ihn nachträgt
export const belegOder = (x, opt) => !x.ohne_beleg ? (x.selbst_gebucht ? [belegWeg(x.beleg, opt), ', ', selbstWeg(x)] : belegWeg(x.beleg, opt)) : kommtNicht(x) ? belegWort(x) : [belegWort(x), ' ', belegAnhaengen('leise mini')];

// Bilder von Belegseiten: höchstens zwei Seiten zugleich, die zuletzt verlangte zuerst. Der Server zeichnet jede neu und nimmt je Konto nur
// wenige an; wer schnell blättert, bekommt so die letzte Seite statt einer Absage.
const wartet = new Map(), laedt = new Map();      // Bild → Adresse

export function seitenBild(bild, adresse) {
  wartet.set(bild, adresse);
  weiter();
}

function weiter() {
  for (const [bild, adresse] of [...wartet].reverse()) {
    if (laedt.has(bild)) continue;                // kommt dran, sobald es fertig ist
    const seiten = new Set(laedt.values());       // dieselbe Seite noch einmal: Der Browser fragt dafür nicht neu
    if (seiten.size >= 2 && !seiten.has(adresse)) continue;
    wartet.delete(bild);
    laedt.set(bild, adresse);
    const fertig = () => {
      bild.removeEventListener('load', fertig); bild.removeEventListener('error', fertig);
      laedt.delete(bild); weiter();
    };
    bild.addEventListener('load', fertig); bild.addEventListener('error', fertig);
    bild.src = adresse;
  }
}
