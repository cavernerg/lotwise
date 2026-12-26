// Die Oberfläche spricht Alltagssprache: Fachwörter der Banken stehen nur im Wörterbuch hinter „In der Fachsprache“.
import test from 'node:test';
import assert from 'node:assert/strict';
import { T } from '../../oberflaeche/js/texte.js';

const ALT = new RegExp(['Effekteneing', '[Aa]uslieferung', '[Ee]inlieferung', '[Kk]upon', 'Vorabpauschale', '[Tt]hesaurier', 'Verbrauchsfolge', 'Rechenprobe', 'Prüff[aä]ll',
  'Prüfpunkt', 'Prüfliste', 'Prüfstand', 'Erträgnisaufstellung', 'Kundenreporting', 'Kontozeile', 'Wertpapierzeile', '[Uu]mbuchung', '[Uu]msatz', '[Uu]msätz', '[Aa]bgleich',
  'abgeglichen', 'Stammpapier', 'Eingangsordner', 'Lfd\\.', 'Abw\\.', 'ggü\\.', 'Anlageklasse', 'Klasse\\b', 'Punkte? (?:ignorier|wieder|zu prüfen|bleibt|wurde)', 'sicher erkannt',
  'Saldo springt', 'Meldeweg', '\\bEinst[aä]nde?\\b'].join('|'));
// Der Block „Vergleichsindex“ verwendet den Fachbegriff bewusst: Er erklärt ihn an Ort und Stelle.
const AUSGENOMMEN = new Set(['erkl.indexFonds']);

function* saetze(o, pfad = []) {
  for (const [k, v] of Object.entries(o)) {
    const p = [...pfad, k];
    if (typeof v === 'string') yield [p.join('.'), v];
    // nur die Zeichenketten einer Funktion, nicht ihre Namen
    else if (typeof v === 'function') for (const m of v.toString().matchAll(/'(?:[^'\\]|\\.)*'|`[^`]*`/g)) yield [p.join('.'), m[0]];
    else if (v && typeof v === 'object') yield* saetze(v, p);
  }
}

test('kein altes Fachwort außerhalb des Wörterbuchs', () => {
  const funde = [...saetze(T)].filter(([p, s]) => !AUSGENOMMEN.has(p) && !/^woerter\..*formen/.test(p) && ALT.test(s.split('In der Fachsprache')[0]));
  assert.deepEqual(funde.map(([p, s]) => p + ': ' + s.slice(0, 80)), []);
});

test('das Wörterbuch nennt zu jedem ersetzten Wort den Fachbegriff', () => {
  const alle = Object.values(T.woerter).map(w => w.text).join(' ');
  for (const w of ['Einstandswert', 'Effekteneingang', 'Auslieferung', 'Kupon', 'Vorabpauschale', 'Thesaurierung', 'Verbrauchsfolge', 'Erträgnisaufstellung', 'Kundenreporting', 'Umsatz', 'Umbuchung', 'Abgleich', 'Rechenprobe', 'Anlageklasse'])
    assert.ok(alle.includes(w), w + ' fehlt im Wörterbuch');
});

// Was in deinem Depot steht, heißt „Buchung“ (docs/gestaltung.md, Wortliste). „eintragen“ als Tuwort darf bleiben.
test('für eine Buchung steht nirgends Eintrag, Handeingabe, Handkurs, außer Kraft oder Import', () => {
  const alt = /\bEintr(ag|ags|ages|äge|ägen)\b|Handeingabe|Handkurs|[Aa]ußer Kraft|\bin Kraft\b|\bImport(e|s|en)?\b|\bimportier/;
  const andere = new Set(['meldungen.serverHilfe', 'meldungen.serverForm']);   // dort ist es eine Zeile der Liste erlaubter Server
  assert.deepEqual([...saetze(T)].filter(([p, s]) => !andere.has(p) && alt.test(s)).map(([p, s]) => p + ': ' + s.slice(0, 100)), []);
  assert.equal(T.woerter.buchung.formen[0], 'Buchung');
});
test('verknüpft wird nur SSO, Belege werden zugeordnet', () => {
  assert.deepEqual([...saetze(T)].filter(([p, s]) => /erknüpf/.test(s) && !/^(konto|meldung)\./.test(p)).map(([p, s]) => p + ': ' + s.slice(0, 100)), []);
});
