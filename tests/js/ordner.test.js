// Ordner-Upload: rekursives Lesen gezogener Einträge (readEntries in Teilen zu höchstens 100), nur PDFs, Unterordner bleiben lokal
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { auswaehlen, ausAuswahl, lesenEintraege } from '../../oberflaeche/js/ordner.js';

const datei = (name, kaputt = false) => ({ isFile: true, isDirectory: false, name,
  file: (ok, fehler) => kaputt ? fehler(new Error('nicht heruntergeladen')) : ok({ name, type: name.endsWith('.pdf') ? 'application/pdf' : '', size: 10 }) });
const ordner = (name, kinder) => ({ isFile: false, isDirectory: true, name,
  createReader: () => { let i = 0; return { readEntries: ok => { const teil = kinder.slice(i, i + 100); i += teil.length; ok(teil); } }; } });

test('Ordner rekursiv, readEntries wiederholt bis leer, gemischt mit Dateien', async () => {
  const viele = Array.from({ length: 250 }, (_, i) => datei(`Beleg ${i}.pdf`));
  const baum = [ordner('Bank', [ordner('2024', viele), ordner('2025', [datei('Beleg 1.pdf'), datei('desktop.ini'), datei('.DS_Store'), datei('Notiz.txt')])]),
    datei('lose.pdf'), ordner('Leer', [])];
  let gemeldet = 0;
  const { dateien, unlesbar } = await lesenEintraege(baum, n => { gemeldet = n; });
  assert.equal(dateien.length, 250 + 4 + 1);
  assert.equal(gemeldet, dateien.length);
  assert.equal(unlesbar.length, 0);
  const zweimal = dateien.filter(d => d.f.name === 'Beleg 1.pdf').map(d => d.ordner).sort();
  assert.deepEqual(zweimal, ['Bank/2024', 'Bank/2025']);                  // gleiche Namen, verschiedene Unterordner
  const { pdfs, andere } = auswaehlen(dateien);
  assert.equal(pdfs.length, 252);
  assert.equal(andere, 3);                                                 // desktop.ini, .DS_Store, Notiz.txt
});

test('nicht lesbare Datei wird übersprungen und mit Unterordner genannt', async () => {
  const { dateien, unlesbar } = await lesenEintraege([ordner('Cloud', [datei('a.pdf'), datei('platzhalter.pdf', true)])]);
  assert.equal(dateien.length, 1);
  assert.deepEqual(unlesbar, [{ name: 'platzhalter.pdf', ordner: 'Cloud' }]);
});

test('Ordnerwahl: Unterordner aus webkitRelativePath', () => {
  const aus = ausAuswahl([{ name: 'x.pdf', webkitRelativePath: 'Bank/2024/x.pdf' }, { name: 'y.pdf', webkitRelativePath: '' }]);
  assert.deepEqual(aus.map(a => a.ordner), ['Bank/2024', '']);
});
