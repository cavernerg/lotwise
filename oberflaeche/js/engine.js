// Rechenkern. Der Teil zwischen den Marken ist durch einen Prüfwert geschützt (tests/js/engine.test.js).
// Nicht hier ändern; Ergänzungen (offene Einstände) stehen in rechnen.js.
// ==ENGINE START==
function DepotEngine(D){
  const tage=D.tage, stand=D.stand, EPS=1e-7;
  const MS=864e5;
  function ord(s){ return Date.UTC(+s.slice(0,4), +s.slice(5,7)-1, +s.slice(8,10))/MS; }
  function isoAus(o){ return new Date(o*MS).toISOString().slice(0,10); }
  // groesster Index i mit tage[i] <= d, sonst -1
  function tagBoden(d){ let lo=0,hi=tage.length-1,r=-1; while(lo<=hi){const m=(lo+hi)>>1; if(tage[m]<=d){r=m;lo=m+1;} else hi=m-1;} return r; }
  // kleinster Index i mit tage[i] >= d, sonst tage.length
  function tagDecke(d){ let lo=0,hi=tage.length-1,r=tage.length; while(lo<=hi){const m=(lo+hi)>>1; if(tage[m]>=d){r=m;hi=m-1;} else lo=m+1;} return r; }
  function kursAm(isin,d){ const i=tagBoden(d); if(i<0) return null; const r=D.kurse[isin]; return r?r[i]:null; }
  function idxAm(name,d){ const i=tagBoden(d); if(i<0) return null; const r=D.index[name]; return r?r[i]:null; }
  // Bewertung zu Beginn eines Zeitraums: Schlusskurs des letzten Handelstags VOR dem Beginn
  // (= Endwert des vorherigen Zeitraums, damit sich Zeitraeume lueckenlos aneinanderreihen).
  // Gibt es keinen Tag davor (Beginn am oder vor Datenbeginn), gilt der Kurs am Beginn.
  function startIndex(d){ const i=tagDecke(d)-1; return i>=0 ? i : tagBoden(d); }
  function kursStart(isin,d){ const i=startIndex(d); if(i<0) return null; const r=D.kurse[isin]; return r?r[i]:null; }
  function idxStart(name,d){ const i=startIndex(d); if(i<0) return null; const r=D.index[name]; return r?r[i]:null; }
  function xirr(f){
    if(!f.length) return null;
    let t0=Infinity; for(const x of f) if(x[0]<t0) t0=x[0];
    const g=r=>{ const b=1+r; let s=0; for(const x of f) s+=x[1]*Math.pow(b,-(x[0]-t0)/365); return s; };
    let a=-0.999999, b=1e4, ga=g(a); const gb=g(b);
    if(!(ga*gb<=0)) return null;
    let m=a;
    for(let i=0;i<200;i++){ m=(a+b)/2; const gm=g(m); if(ga*gm<=0) b=m; else { a=m; ga=gm; } }
    return m;
  }
  function effektiv(t,ang){
    const o=ang&&ang[t.id]; if(!o) return t;
    const e=Object.assign({},t);
    if(o.einstand!=null && isFinite(o.einstand)) e.einstand=o.einstand;
    if(o.datum) e.datum=o.datum;
    e._eigen=true; return e;
  }
  // opt: {von (iso|null), bis (iso), steuer (bool), div (bool), index (name|null)}
  function tranche(t,opt){
    const von=opt.von||null, bis=opt.bis||stand;
    if(t.datum>bis) return null;
    const imZeitraum = !von || t.datum>=von;
    let startStk, einsatz, start, schaetz=false;
    if(imZeitraum){ startStk=t.stueck; einsatz=t.einstand; start=t.datum; }
    else {
      let ab=0; for(const a of t.abgaenge) if(a.datum<von) ab+=a.stueck;
      startStk=t.stueck-ab;
      start=von;
      if(startStk<=EPS*Math.max(1,t.stueck)){
        // kein Bestand mehr, aber Ertrag im Zeitraum (z. B. Dividende nach dem Verkauf): nur der Ertrag zaehlt
        if(!t.ertraege.some(e=>e.datum>=von && (e.datum<=bis || bis>=stand))) return null;
        startStk=0; einsatz=0;
      } else {
        const k=kursStart(t.isin,von);
        if(k==null){ einsatz=t.einstand*startStk/t.stueck; schaetz=true; } else einsatz=startStk*k;
      }
    }
    const fl=[[ord(start),-einsatz]];
    let verkauf=0, ertr=0, ertrB=0, ertrN=0, geb=imZeitraum?(t.gebuehren||0):0, st=imZeitraum?(t.steuern||0):0, verkStk=0, letzterAbg=null;
    const abgIn=[], ertIn=[];
    for(const a of t.abgaenge){
      if(a.datum>bis && bis<stand) continue;
      if(!imZeitraum && a.datum<von) continue;
      const v=opt.steuer? a.netto : (a.brutto-(a.gebuehren||0));
      fl.push([ord(a.datum),v]); verkauf+=v; verkStk+=a.stueck; geb+=a.gebuehren||0; st+=a.steuern||0; abgIn.push(a);
      if(!letzterAbg||a.datum>letzterAbg) letzterAbg=a.datum;
    }
    for(const e of t.ertraege){
      if(e.datum>bis && bis<stand) continue;
      if(!imZeitraum && e.datum<von) continue;
      ertrB+=e.brutto; ertrN+=e.netto; st+=(e.brutto-e.netto); ertIn.push(e);
      if(opt.div){ const v=opt.steuer?e.netto:e.brutto; fl.push([ord(e.datum),v]); ertr+=v; }
    }
    let endStk;
    if(bis>=stand) endStk=t.rest; else { endStk=startStk-verkStk; }
    if(Math.abs(endStk)<=EPS*Math.max(1,t.stueck)) endStk=0;
    let wert=0, kursEnde=null;
    if(endStk>0 && startStk>0){
      kursEnde=kursAm(t.isin,bis);
      if(kursEnde==null){ wert=einsatz*endStk/startStk; schaetz=true; } else wert=endStk*kursEnde;
      fl.push([ord(bis),wert]);
    }
    let summe=0; for(const x of fl) summe+=x[1];
    const gewinn=summe;
    const offen= endStk>0&&startStk>0 ? wert-einsatz*endStk/startStk : 0;
    const ende= endStk>0 ? bis : (letzterAbg||bis);
    // Bestand zu Beginn ist zum Schlusskurs des Vortags bewertet: Haltedauer zaehlt ab dem Vortag
    const t0= ord(start)-(imZeitraum?0:1);
    const tage_= ord(ende)-t0;
    // Vergleichsindex
    let idx=null;
    if(opt.index && D.index[opt.index]){
      const i0= imZeitraum ? idxAm(opt.index,start) : idxStart(opt.index,start);
      if(i0!=null && i0>0){
        const ant=startStk>0? einsatz/i0 : 0; const ifl=[[ord(start),-einsatz]]; let ok=true;
        for(const a of abgIn){ const ia=idxAm(opt.index,a.datum<=stand?a.datum:stand); if(ia==null){ok=false;break;} ifl.push([ord(a.datum), ant*(a.stueck/startStk)*ia]); }
        if(ok && endStk>0 && startStk>0){ const ie=idxAm(opt.index,bis); if(ie==null) ok=false; else ifl.push([ord(bis), ant*(endStk/startStk)*ie]); }
        if(ok){ let s=0; for(const x of ifl) s+=x[1]; idx={gewinn:s, fl:ifl}; }
      }
    }
    if(startStk===0) endStk=0;
    let status = endStk<=0 ? 'verkauft' : (endStk < startStk-EPS*Math.max(1,t.stueck) || (!imZeitraum && startStk<t.stueck-EPS)) ? 'teil' : 'bestand';
    if(endStk>0 && bis>=stand && t.rest<t.stueck-EPS) status='teil';
    return { t, fl, einsatz, verkauf, ertraege:ertr, ertrB, ertrN, wert, gewinn, offen, realisiert:gewinn-offen-ertr,
      rendite: einsatz>0? gewinn/einsatz : null, tage:tage_, t0, start, ende, startStk, endStk, kursEnde, gebuehren:geb, steuern:st,
      imZeitraum, status, schaetz, idx, abgIn, ertIn, _pa:undefined };
  }
  function pa(r){ if(r._pa===undefined) r._pa=xirr(r.fl); return r._pa; }
  function gruppe(rs){
    const fl=[]; let einsatz=0,verkauf=0,ertraege=0,ertrB=0,ertrN=0,wert=0,gewinn=0,offen=0,geb=0,st=0, idxG=0, idxN=0, idxFehlt=0, s=Infinity, e=-Infinity;
    const ifl=[];
    for(const r of rs){
      for(const x of r.fl) fl.push(x);
      einsatz+=r.einsatz; verkauf+=r.verkauf; ertraege+=r.ertraege; ertrB+=r.ertrB; ertrN+=r.ertrN; wert+=r.wert; gewinn+=r.gewinn; offen+=r.offen; geb+=r.gebuehren; st+=r.steuern;
      if(r.idx){ idxG+=r.idx.gewinn; idxN++; for(const x of r.idx.fl) ifl.push(x); } else idxFehlt++;
      const a=r.t0, b=ord(r.ende); if(a<s) s=a; if(b>e) e=b;
    }
    const g={ fl, einsatz, verkauf, ertraege, ertrB, ertrN, wert, gewinn, offen, realisiert:gewinn-offen-ertraege, gebuehren:geb, steuern:st,
      rendite: einsatz>0? gewinn/einsatz:null, tage: rs.length? e-s : 0, n:rs.length, idxFl:ifl,
      idx: idxN? {gewinn:idxG, n:idxN, fehlt:idxFehlt}:null, _pa:undefined };
    return g;
  }
  function paIdx(g){ if(g._paI===undefined) g._paI = g.idxFl && g.idxFl.length ? xirr(g.idxFl) : (g.idx&&g.idx.fl? xirr(g.idx.fl):null); return g._paI; }
  // Verlauf: Depotwert und Einstand der Restbestaende je Tag
  function verlauf(ts,opt){
    const n=tage.length, bis=opt.bis||stand;
    const iEnd=tagBoden(bis); if(iEnd<0) return null;
    let minD=null; for(const t of ts){ if(!minD||t.datum<minD) minD=t.datum; }
    if(!minD) return null;
    let i0 = opt.von ? tagDecke(opt.von) : tagDecke(minD);
    if(i0>iEnd) return null;
    const proIsin=new Map();
    const kap=new Float64Array(n+1);
    for(const t of ts){
      if(t.datum>bis) continue;
      let m=proIsin.get(t.isin); if(!m){ m={stk:new Float64Array(n+1), kost:new Float64Array(n+1)}; proIsin.set(t.isin,m); }
      const ia=Math.min(tagDecke(t.datum),n);
      const proStk=t.einstand/t.stueck;
      m.stk[ia]+=t.stueck; m.kost[ia]+=t.einstand; kap[ia]+=t.einstand;
      let ab=0;
      for(const a of t.abgaenge){ const ib=Math.min(tagDecke(a.datum),n); m.stk[ib]-=a.stueck; m.kost[ib]-=a.stueck*proStk; kap[ib]-=a.stueck*proStk; ab+=a.stueck; }
    }
    const len=iEnd-i0+1, wert=new Float64Array(len), kapital=new Float64Array(len);
    for(const [isin,m] of proIsin){
      const kr=D.kurse[isin]; let s=0,k=0;
      for(let i=0;i<=iEnd;i++){
        s+=m.stk[i]; k+=m.kost[i];
        if(i>=i0 && s>1e-9){ const p=kr[i]; wert[i-i0]+= p!=null ? s*p : k; }
      }
    }
    let c=0; for(let i=0;i<=iEnd;i++){ c+=kap[i]; if(i>=i0) kapital[i-i0]=Math.max(0,c); }
    return {i0, iEnd, wert, kapital};
  }
  function zeitraum(z, frei){
    const jahr=+stand.slice(0,4);
    const minus=(n)=>{ const y=+stand.slice(0,4)-n; return y+stand.slice(4); };
    switch(z){
      case 'lj': return {von:jahr+'-01-01', bis:stand, text:'laufendes Jahr '+jahr};
      case '1j': return {von:minus(1), bis:stand, text:'letzte 12 Monate'};
      case '3j': return {von:minus(3), bis:stand, text:'letzte 3 Jahre'};
      case '5j': return {von:minus(5), bis:stand, text:'letzte 5 Jahre'};
      case 'frei': {
        let von=frei&&frei.von||null, bis=frei&&frei.bis||stand; if(bis>stand) bis=stand; if(von&&von>bis) von=bis;
        return {von, bis, text:'frei'};
      }
      default:
        if(/^j\d{4}$/.test(z)){ const y=z.slice(1); return {von:y+'-01-01', bis: (y+'-12-31')>stand?stand:y+'-12-31', text:'Jahr '+y}; }
        return {von:null, bis:stand, text:'seit Kauf'};
    }
  }
  return {ord, isoAus, tagBoden, tagDecke, kursAm, idxAm, xirr, effektiv, tranche, pa, gruppe, paIdx, verlauf, zeitraum, stand};
}
// ==ENGINE END==
export { DepotEngine };
