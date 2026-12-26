// Baustein „Rechnung“ (ui/rechnung.js): Balken als Wasserfall, Sätze zum Strich; ohne Browser prüfbar.
import test from 'node:test';
import assert from 'node:assert/strict';
import { stufen, strichSatz, strichWeg, geprueft } from '../../oberflaeche/js/ui/rechnung.js';
import { ohneBetraege } from '../../oberflaeche/js/format.js';
import { T } from '../../oberflaeche/js/texte.js';

const w = (...werte) => stufen(werte.map(wert => ({ wert })));

test('jeder Balken beginnt, wo der vorige aufhört', () => {
  assert.deepEqual(w(600, 400), [{ von: 0, breite: 600 }, { von: 600, breite: 400 }]);
  assert.deepEqual(w(1000, -400), [{ von: 0, breite: 1000 }, { von: 600, breite: 400 }]);
});
test('unter null: die Null gehört immer zum Maßstab', () => {
  assert.deepEqual(w(500, -1000), [{ von: 500, breite: 500 }, { von: 0, breite: 1000 }]);
  assert.deepEqual(w(-100, -300), [{ von: 750, breite: 250 }, { von: 0, breite: 750 }]);
});
test('kleine Beträge bleiben sichtbar und im Bild', () => {
  const [, b, c] = w(1000, -0.01, 0.01);
  for (const x of [b, c]) { assert.equal(x.breite, 3); assert.ok(x.von >= 0 && x.von + x.breite <= 1000); }
});
test('eine Zeile, lauter Nullen: keine Balken; fehlender Betrag und Null ohne Balken', () => {
  assert.equal(w(5), null); assert.equal(w(0, 0), null); assert.equal(w(), null); assert.equal(w(null, null), null);
  assert.deepEqual(w(100, null, 100).map(x => x.breite), [500, 0, 500]);
});

test('die Rechnung muss aufgehen, sonst ist der Strich gestrichelt und der Fehler steht in der Konsole', () => {
  const belegt = { art: 'belegt', grund: null, n: 0 }, alt = console.error, laut = [];
  console.error = (...x) => laut.push(x);
  try {
    assert.equal(geprueft([{ wert: 0.1 }, { wert: 0.2 }], 0.3, belegt).art, 'belegt');
    assert.equal(geprueft([{ wert: 10 }, { wert: -3.004 }], 7, belegt).art, 'belegt');
    assert.equal(laut.length, 0);
    assert.deepEqual([geprueft([{ wert: 10 }, { wert: 1 }], 12, belegt).art, geprueft([{ wert: 10 }, { wert: 1 }], 12, belegt).grund], ['offen', 'unbekannt']);
    assert.ok(laut.length >= 1);
    // ein fehlender Betrag zählt 0 und macht die Summe immer gestrichelt; ein genannter Grund bleibt
    assert.equal(geprueft([{ wert: 10 }, { wert: null }], 10, belegt).art, 'offen');
    assert.equal(geprueft([{ wert: 10 }, { wert: null }], 10, { art: 'offen', grund: 'preisFehlt', n: 1 }).grund, 'preisFehlt');
  } finally { console.error = alt; }
});

test('zu jedem Grund ein Satz; Anzahlen überstehen „Beträge verbergen“', () => {
  const gruende = ['preisFehlt', 'erloesFehlt', 'geschaetzt', 'belegFehlt', 'devisenkurs', 'probe', 'frage', 'kurs', 'konto', 'abgleich', 'stoerung', 'eigen', 'unbekannt'];
  for (const grund of gruende) for (const n of [1, 2, 17]) for (const umfang of ['kauf', 'zahlungen', 'gesamt']) {
    const s = strichSatz({ art: grund === 'eigen' ? 'einfach' : 'offen', grund, n, fehlt: { kauf: n, verkauf: 0, zahlung: n }, umfang, mehr: n === 17 });
    assert.ok(s && !/undefined|=>/.test(s), grund);
    assert.equal(ohneBetraege(s), s);
    assert.equal(s.endsWith(T.re.mehr), n === 17 && grund !== 'eigen');
    assert.ok(/^[A-ZÄÖÜ0-9]/.test(s) && !s.includes('gestrichelt'), s);           // die Lage, nicht das Zeichen
  }
  const beleg = (kauf, verkauf, zahlung) => strichSatz({ art: 'offen', grund: 'belegFehlt', fehlt: { kauf, verkauf, zahlung } });
  assert.equal(strichSatz({ art: 'offen', grund: 'preisFehlt', n: 1, erloese: 1, mehr: true }), 'Es fehlen ein Kaufpreis und ein Erlös');
  assert.equal(strichSatz({ art: 'offen', grund: 'preisFehlt', n: 2, erloese: 3, mehr: true }), 'Es fehlen 2 Kaufpreise und 3 Erlöse');
  assert.equal(beleg(0, 0, 2), 'Zu 2 Zahlungen fehlt der Beleg');
  assert.equal(beleg(1, 0, 1), 'Zu einem Kauf und einer Zahlung fehlt der Beleg');
  assert.equal(beleg(3, 1, 2), 'Zu 3 Käufen, einem Verkauf und 2 Zahlungen fehlt der Beleg');
  assert.equal(strichSatz({ art: 'offen', grund: 'kurs', n: 1, datum: '2026-11-02' }), 'Der Kurs ist vom 02.11.2026');
  assert.equal(strichSatz({ art: 'offen', grund: 'abgleich', n: 1, abweichung: true }), T.re.abweichung);
  assert.equal(strichSatz({ art: 'belegt', umfang: 'gesamt' }), 'Alles belegt.');
  assert.equal(strichSatz({ art: 'belegt', umfang: 'gesamt', bis: '2026-11-30' }), 'Belegt bis zum 30.11.2026. Neuere Kontobewegungen kennt Lotwise erst mit dem nächsten Kontoauszug.');
  assert.equal(strichSatz({ art: 'belegt', umfang: 'kauf' }), 'Alles belegt.');
  assert.equal(strichSatz({ art: 'einfach', grund: null }), '');
});

test('ein Weg dorthin, wo man es beheben kann', () => {
  const weg = (grund, mehr) => strichWeg({ art: 'offen', grund, n: 1, wo: { isin: 'ZZ00AAAA0001', id: 7, beleg: 'dok/17' }, ...mehr });
  assert.deepEqual(weg('frage'), { text: 'Frage klären', href: '#/belege' });
  assert.match(weg('preisFehlt').href, /k=7/); assert.match(weg('probe').href, /dokumente\/17\/datei/);
  assert.equal(weg('unbekannt'), null); assert.equal(weg('stoerung'), null); assert.equal(strichWeg({ art: 'einfach', grund: 'eigen' }), null);
});
