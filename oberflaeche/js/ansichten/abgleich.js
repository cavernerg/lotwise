// Vergleich mit der Bank (Reiter der Seite „Belege“): links die Depotauszüge, rechts je Papier die Stückzahl laut Bank und die
// eingetragene (api_formate.md 9). Nur eine Abweichung ist markiert; ihre Frage steht darunter in eigener Kachel, im selben Aufbau und mit denselben
// Antworten wie unter „Offene Fragen“ (pruefFall). Bei mehreren wählt „Klären“, welche. Die Kurse stehen zugeklappt unter der Tabelle.
import { $, el, ersetze } from '../dom.js';
import { depotListe, liste, papier } from '../daten.js';
import { betrag, datum, nf2, pct, stk } from '../format.js';
import { S, adresse, seitenLink } from '../zustand.js';
import { T } from '../texte.js';
import { ladeFehler } from '../ui/felder.js';
import { wahlKnopf } from '../ui/ablage.js';
import { B, aufklapper, kachel, kachelFlaeche, kachelReihe, laedtBaender, laedtText, leereAnsicht } from '../ui/bausteine.js';
import { folgeSetzen, nurErsteBelege, ohneBelege } from './belege.js';
import { pruefFall, titelFokus } from './pruefung.js';

// Ein Auszug ist Stichtag plus Depot; so steht er auch in der Adresse (b=2026-09-30~depot). Adressen ohne Depot gelten auch.
const schluessel = x => x.stichtag + '~' + x.depot;

export function abgleich(box) {
  const inhalt = el('div', null, laedtBaender());
  ersetze(box, inhalt);
  return (async () => {
    try {
      const { stichtage, hinweise = [] } = await liste('/api/abgleich');
      if (hinweise.length) inhalt.before(el('ul', { class: 'muted', id: 'abglHinweise' }, hinweise.map(h => el('li', null, T.abgl.waehrungFalsch(T.abgl.waehrungFeld[h.feld] || h.feld, h.bei.join(', '))))));
      if (!stichtage.length) { if (await ohneBelege()) nurErsteBelege(); ersetze(inhalt, leereAnsicht('anfang', { titel: T.abgl.leerTitel, satz: T.abgl.leerText, knoepfe: [wahlKnopf({ text: T.abgl.zuBelegen, art: 'haupt' })] })); return; }
      const depots = new Set(stichtage.map(x => x.depot)).size > 1 ? await depotListe() : [];   // der Depotname steht nur bei mehreren Depots da
      const name = x => depots.length ? (depots.find(d => d.id === x.depot) || { name: x.depot }).name : '';
      const st = [...stichtage].sort((a, b) => b.stichtag.localeCompare(a.stichtag) || name(a).localeCompare(name(b), 'de')), b = st.find(x => schluessel(x) === S.b) || st.find(x => x.stichtag === S.b) || st[0];
      const tafel = el('div', { class: 'k-rand' }, laedtText()), rechts = el('div', { class: 'fr-abgl' }, kachel('h-abg', T.abgl.auszug(datum(b.stichtag), name(b)), null, null, tafel));
      rechts.querySelector('h2').tabIndex = -1;
      ersetze(inhalt, kachelReihe('liste', kachelFlaeche('nav', { class: 'fr-berichte', 'aria-label': T.abgl.berichte }, el('ul', { class: 'berichte' }, st.map(x => el('li', null, el('a', { href: adresse('abgleich', '', { b: schluessel(x) }), 'aria-current': x === b ? 'true' : null },
        datum(x.stichtag), name(x) ? el('span', { class: 't2' }, name(x)) : null, el('span', { class: 't2' }, x.abweichung ? el('mark', null, T.abgl.nAbw(x.abweichung)) : T.abgl.stimmt)))))), rechts));
      const { positionen } = await liste('/api/abgleich?stichtag=' + encodeURIComponent(b.stichtag) + '&depot=' + encodeURIComponent(b.depot));
      const ab = x => x.status === 'abweichung';
      const pos = [...positionen].sort((x, y) => ab(y) - ab(x) || papier(x.isin).name.localeCompare(papier(y.isin).name, 'de')), n = pos.filter(ab).length;
      const papierLink = x => el('a', { href: seitenLink('papier', x.isin) }, papier(x.isin).name);
      const differenz = x => { const u = (x.bank || 0) - (x.app || 0); return (u > 0 ? '+' : '') + stk(u); };
      // offene Fragen zu diesem Auszug: die gewählte (p in der Adresse), sonst die erste
      const mitFrage = pos.filter(x => ab(x) && x.pruefpunkt_id), punkte = mitFrage.length ? (await liste('/api/pruefliste')).pruefpunkte : [];
      const offen = mitFrage.map(x => punkte.find(p => p.id === x.pruefpunkt_id)).filter((p, i, l) => p && l.indexOf(p) === i), frage = offen.find(p => String(p.id) === S.p) || offen[0] || null;
      folgeSetzen(offen.map(p => String(p.id)));
      const klaeren = x => offen.some(p => p.id === x.pruefpunkt_id) ? el('span', { class: 'sub' }, el('a', { href: adresse('belege', '', { t: 'bank', p: String(x.pruefpunkt_id), b: schluessel(b) }), 'aria-label': T.abgl.klaerenAria(papier(x.isin).name),
        'aria-current': x.pruefpunkt_id === frage.id ? 'true' : null }, T.abgl.klaeren)) : null;
      const fall = frage ? kachelFlaeche('section', { class: 'pfall', id: 'pfall' }) : null;
      ersetze(tafel, el('p', null, T.abgl.nStimmen(pos.length - n, pos.length)),
        el('table', { class: 't schmal t-abgl' },
          el('thead', null, el('tr', null, el('th', { scope: 'col' }, T.abgl.papier), [T.abgl.bank, T.abgl.app, T.abgl.unterschied].map(t => el('th', { class: 'n', scope: 'col' }, t)))),
          el('tbody', null, pos.map(x => el('tr', null, el('th', { scope: 'row' }, papierLink(x), x.ursache && ab(x) ? el('span', { class: 'sub' }, T.abgl.ursache[x.ursache] || x.ursache) : null),
            el('td', { class: 'n' }, el('span', { class: 'nur-schmal sub' }, T.abgl.bank + ' '), stk(x.bank)), el('td', { class: 'n' }, el('span', { class: 'nur-schmal sub' }, T.abgl.app + ' '), stk(x.app)),
            el('td', { class: 'n' + (ab(x) || x.status === 'quittiert' ? '' : ' nb') }, ab(x) ? [el('mark', null, differenz(x)), klaeren(x)] : x.status === 'quittiert' ? [differenz(x), el('span', { class: 'sub' }, T.abgl.hingenommen)] : '–'))))),
        kurse(b, pos, papierLink));
      if (fall) rechts.append(fall);
      if (!fall) titelFokus($('h-abg'));
      else { await pruefFall(fall, frage); if (S.p && fall.isConnected && fall.getBoundingClientRect().top > innerHeight) fall.scrollIntoView({ block: 'start' }); }
    } catch (e) { ersetze(inhalt, ladeFehler(T.laden.bank, e, () => abgleich(box))); }
  })();
}

// Kurse und Werte der Bank neben denen von Lotwise; Unterschied wie überall Bank minus Lotwise (der Server rechnet andersherum); die Summe sind die gedruckten Marktwerte
function kurse(b, pos, papierLink) {
  const wert = pos.reduce((s, x) => s + x.bank * (x.kurs_bank || 0), 0), weit = x => x.kursabweichung != null && Math.abs(x.kursabweichung) > 0.01;
  const kopf = [T.abgl.kursBank, T.abgl.kursApp, T.abgl.unterschied, T.abgl.wertBank], kurs = k => k != null ? nf2.format(k) : '–';
  return aufklapper('kurse/' + b.stichtag + '/' + b.depot, T.abgl.kurse(pos.filter(weit).length), [el('p', { class: 'marktwerte' }, T.abgl.marktwerte(betrag(b.marktwert_bank || 0), betrag(b.marktwert_app || 0))),
    el('div', { class: 'tab-scroll' }, el('table', { class: 't t-kurse' }, el('thead', null, el('tr', null, el('th', { scope: 'col' }, T.abgl.papier), kopf.map(t => el('th', { class: 'n', scope: 'col' }, t)))),
      el('tbody', null, pos.map(x => el('tr', null, el('th', { scope: 'row' }, papierLink(x)), el('td', { class: 'n' }, kurs(x.kurs_bank)), el('td', { class: 'n' }, kurs(x.kurs_app)),
        el('td', { class: 'n' }, x.kursabweichung == null ? '–' : weit(x) ? el('b', null, pct(0 - x.kursabweichung)) : pct(0 - x.kursabweichung)), el('td', { class: 'n' }, x.kurs_bank != null ? B(x.bank * x.kurs_bank) : '–')))),
      el('tfoot', null, el('tr', null, el('th', { scope: 'row' }, T.abgl.summe), el('td'), el('td'), el('td', { class: 'n' }, b.marktwert_bank ? pct(1 - (b.marktwert_app || 0) / b.marktwert_bank) : '–'), el('td', { class: 'n' }, B(wert)))))),
    el('p', { class: 'muted klein' }, T.abgl.fuss)], { class: 'fr-auf fr-kurse' });
}
