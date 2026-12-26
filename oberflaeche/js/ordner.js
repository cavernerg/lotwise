// Ganze Ordner hochladen: gezogene Einträge (webkitGetAsEntry) rekursiv lesen, aus „Ordner auswählen“ (webkitdirectory) den
// Unterordner aus webkitRelativePath nehmen; nur PDFs gehen an den Server, andere und versteckte Dateien werden gezählt.
// Unterordnernamen bleiben im Browser (nur für die Anzeige).

const VERSTECKT = /^(\.|desktop\.ini$|thumbs\.db$|ehthumbs\.db$|icon\r?$)/i;
export const istPdf = f => /\.pdf$/i.test(f.name) || f.type === 'application/pdf';
const ordnerVon = pfad => { const i = pfad.lastIndexOf('/'); return i > 0 ? pfad.slice(0, i) : ''; };

// readEntries liefert höchstens 100 Einträge je Aufruf: so lange wiederholen, bis es leer ist
function alleEintraege(leser) {
  return new Promise((fertig, fehler) => {
    const aus = [];
    const weiter = () => leser.readEntries(teil => { if (!teil.length) fertig(aus); else { aus.push(...teil); weiter(); } }, fehler);
    weiter();
  });
}
const dateiVon = eintrag => new Promise((fertig, fehler) => eintrag.file(fertig, fehler));

// eintraege: FileSystemEntry (Dateien und Ordner gemischt); melde(n) wird beim Finden aufgerufen
export async function lesenEintraege(eintraege, melde = () => {}) {
  const aus = [], unlesbar = [];
  const geh = async (e, ordner) => {
    if (e.isDirectory) {
      let kinder = [];
      try { kinder = await alleEintraege(e.createReader()); } catch (x) { unlesbar.push({ name: e.name, ordner }); return; }
      for (const k of kinder) await geh(k, ordner ? ordner + '/' + e.name : e.name);
    } else if (e.isFile) {
      try { aus.push({ f: await dateiVon(e), ordner }); melde(aus.length); }
      catch (x) { unlesbar.push({ name: e.name, ordner }); }
    }
  };
  for (const e of eintraege) await geh(e, '');
  return { dateien: aus, unlesbar };
}

// Aus <input webkitdirectory>: der Pfad steht in webkitRelativePath
export const ausAuswahl = dateien => dateien.map(f => ({ f, ordner: ordnerVon(f.webkitRelativePath || '') }));

// Nur PDFs; versteckte und andere Dateien zählen
export function auswaehlen(posten) {
  const pdfs = [], andere = [];
  for (const p of posten) (istPdf(p.f) && !VERSTECKT.test(p.f.name) ? pdfs : andere).push(p);
  return { pdfs, andere: andere.length };
}
