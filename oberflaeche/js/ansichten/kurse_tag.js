// Kurse tagsüber (GET /api/kurse-tag, api_formate.md 18): Tafel für Verwalter in den Einstellungen (Bedingungen der Quelle
// bestätigen), Schalter je Konto dort im Reiter Benachrichtigungen, Zustand je Regel auf der Seite Meldungen, letzter Kurs auf der Seite des Papiers. Sonst
// erscheinen diese Kurse nirgends. Hat der Betreiber sie abgeschaltet, ist von alldem nichts zu sehen.
import { el, ersetze } from '../dom.js';
import { api, sende } from '../api.js';
import { STATUS, ladeStatus } from '../daten.js';
import { nf2, zeitpunkt } from '../format.js';
import { adresse } from '../zustand.js';
import { T } from '../texte.js';
import { fehlerAmKnopf, ladeFehler } from '../ui/felder.js';
import { abschnitt, hinweis, laedtText } from '../ui/bausteine.js';
import { erkl } from '../ui/erklaerung.js';
import { schalter } from '../ui/schalter.js';

const K = () => T.kurseTag;
// Was man vor dem Bedienen wissen muss, steht als Satz im Abschnitt (auch für einstellungen.js, meldungen.js und konto.js).
// art: Darf er länger sein, weil er zu einer Einwilligung, Folge oder Warnung gehört (docs/gestaltung.md, Abschnitt 2)?
export const satz = (text, art, props = {}) => el('p', { class: 'satz', 'data-satz': art || null, ...props }, text);
const stand = () => (STATUS && STATUS.meldungen && STATUS.meldungen.kurse_tag) || null;
const bedingungen = q => el('a', { href: q.link, target: '_blank', rel: 'noopener noreferrer' }, K().bedingungen(q.name));
const quelleText = q => [K().quelle(q.name, q.plaetze, q.verzoegerung_min), ' ', q.satz];

// Warum gerade nichts kommt: die ganze Quelle oder einzelne Plätze
const gruende = s => K().grund[s.grund] ? [K().grund[s.grund]] : Object.entries(s.ruht).map(([platz, g]) => platz + ': ' + K().ruht[g]);

// Speichern, dann den Zustand und die Tafel neu laden
const setze = (pfad, daten) => sende(pfad, daten, 'PUT').then(() => T.meldungen.gespeichert);

// Tafel in den Einstellungen, nur für Verwalter
export function kurseTagBestaetigen() {
  if (!stand() || !stand().bestaetigen) return null;
  const box = el('div', null, laedtText());
  const zeigen = async () => {
    const d = await api('/api/kurse-tag'), q = d.quelle, z = d.zustimmung;
    ersetze(box, satz([quelleText(q), ' ', bedingungen(q)], 'einwilligung'), satz(K().anfragen(q.hosts), 'einwilligung'),
      schalter('kurse_tag_bedingungen', K().bestaetigen(q.name), !!z, { 'data-schreibt': '' }, an => setze('/api/kurse-tag/zustimmung', { fassung: an ? q.fassung : null }), neu),
      satz(z ? K().bestaetigt(zeitpunkt(z.zeit), z.konto) : K().ohneBestaetigung, 'einwilligung', { id: 'kurseTagStand' }));
  };
  const neu = () => ladeStatus().then(zeigen);
  const versuchen = () => zeigen().catch(e => ersetze(box, ladeFehler(T.laden.kurseTag, e, versuchen)));
  versuchen();
  return abschnitt('h-kurse-tag', K().titel, K().wozu, box);
}

// Tafel mit dem Schalter des Kontos (Einstellungen, Reiter Benachrichtigungen)
export function kurseTagTafel() {
  if (!stand()) return null;
  const box = el('div', null, laedtText());
  const zeigen = async () => {
    const d = await api('/api/kurse-tag'), q = d.quelle;
    const frei = !!d.zustimmung;
    ersetze(box, schalter('kurse_tag', K().einschalten, d.an, { 'data-schreibt': '', disabled: !frei && !d.an, 'aria-describedby': frei ? null : 'kurseTagHilfe' }, an => setze('/api/meldungen/einstellungen', { kurse_tag: an }), neu),
      frei ? satz([erkl(K().quelleKurz(q.name, q.verzoegerung_min), [K().hilfe(q.takt_min), ' ', quelleText(q)]), ' ', bedingungen(q)])
        : satz(d.verwalter ? [K().gesperrtVerwalter, ' ', el('a', { href: adresse('einstellungen', 'h-kurse-tag') }, K().zuEinstellungen)] : K().gesperrt, 'warnung', { id: 'kurseTagHilfe' }),
      d.an && frei ? gruende(d.stand).map(g => hinweis('', 'ca', K().titel, g, null, { role: 'status' })) : null);
  };
  const neu = () => ladeStatus().then(zeigen);
  const versuchen = () => zeigen().catch(e => ersetze(box, ladeFehler(T.laden.kurseTag, e, versuchen)));
  versuchen();
  return abschnitt('h-kurse-tag-an', K().titel, K().unter, box);
}
// Seite Meldungen: jede Kursregel in seite sagt, ob sie tagsüber prüft
export function kurseTagRegeln(seite) {
  if (!stand()) return;
  api('/api/kurse-tag').then(d => {
    for (const [id, r] of Object.entries(d.regeln)) {
      const zeile = seite.querySelector(`li.regel[data-regel="${id}"]`);
      if (zeile) zeile.querySelector('.bn-text').append(el('span', { class: 'es-zusatz regel-tagsueber' }, K().regel[r.stand](r.platz, d.quelle)));
    }
  }).catch(e => fehlerAmKnopf(e));
}

// Zeile auf der Seite des Papiers; leer, solange es keinen Kurs gibt, der jünger ist als der letzte Schlusskurs
export function kurseTagZeile(isin) {
  if (!stand() || !stand().an) return null;
  const p = el('p', { class: 'muted klein kurs', id: 'kursTagsueber', hidden: true });
  api('/api/kurse-tag').then(d => {
    const k = (d.kurse || {})[isin];
    if (!k) return;
    p.hidden = false;
    ersetze(p, K().zuletzt(nf2.format(k.preis) + ' ' + (k.waehrung === 'EUR' ? '€' : k.waehrung), zeitpunkt(k.zeit)), ' (', k.platz, ', ',
      erkl(K().verzoegert(d.quelle.verzoegerung_min), K().verzoegertHilfe), '). ', K().ohneGewaehr(d.quelle.name));
  }).catch(() => {});                                  // die Seite kommt auch ohne diese Zeile aus
  return p;
}
