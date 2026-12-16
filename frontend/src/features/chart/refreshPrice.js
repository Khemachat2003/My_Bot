// ดึงแท่งเทียน + markers แล้ววาดกราฟ — /api/candles, /api/signals/markers, /api/symbol
// ย้ายจาก index.html เดิม (_archive/index.legacy.html) บรรทัด 2612–2659 แบบ move-only

import { drawLWChart, syncLWHistView } from './drawLwChart.js';
import { lwChart } from './lwChartInit.js';
import { fetchJSON } from '../../shared/api/client.js';
import { setMarkersCache } from '../../shared/lib/markersCache.js';
import { symbolList } from '../watchlist/index.js';
import { updatePriceHeroSymbol } from '../price-hero/index.js';
import { clearChartState, setChartState } from './chartState.js';
import { filterMarkersForSymbol } from './markerStyle.js';

async function refreshPrice(showLoading=false){
  try{
    const tf=document.querySelector('#tfGroup .tf-btn.active')?.dataset.tf||'1m';
    let sym='';
    const symSel=document.getElementById('chartSymbol');
    if(symSel&&symSel.value) sym=symSel.value;
    if(!sym){ try{ const s=await fetchJSON('/api/symbol'); if(s&&s.symbol){sym=s.symbol;}}catch(e){} }
    if(!sym) sym='frxXAUUSD';
    window.__symSync&&window.__symSync(); // C-14: sync ปุ่ม symbol picker (watchlist เปลี่ยน select ตรง ๆ ก็ตาม)
    const wrap=document.getElementById('lwWrap');
    if(showLoading && wrap){
      wrap.classList.add('loading');   // ← แสดง loading เฉพาะตอนผู้ใช้กดเปลี่ยน TF/symbol เอง
      setChartState('loading','กำลังโหลดกราฟ','กำลังดึงข้อมูลราคาและสัญญาณ',false);
    }
    // fetch candles + markers พร้อมกัน → เปลี่ยน TF เร็วขึ้น
    // C-4: markers ที่ได้ถูก setMarkersCache ไว้ให้ตารางสัญญาณอ่านด้วย (ไม่ต้องยิง API ซ้ำ)
    const [[prices,rawMarkers]]=await Promise.all([
      Promise.all([
        (async()=>{
          // C-17: count ตามประวัติที่ผู้ใช้ขยาย (load-more ฝั่งซ้าย) — เปลี่ยน TF/symbol
          // แล้ว syncLWHistView รีเซ็ตกลับ 300 เอง (คีย์รูปแบบเดียวกับ _lwFitKey)
          let p=await fetchJSON('/api/candles?tf='+tf+'&count='+syncLWHistView(tf+'|'+sym)+'&symbol='+encodeURIComponent(sym));
          // กรณี Deriv ตอบข้อมูลไม่ครบ → ลองยิง count ใหญ่ขึ้นอีกครั้งกันกราฟเหลือ 1-2 แท่ง
          if(Array.isArray(p)&&p.length<30) p=await fetchJSON('/api/candles?tf='+tf+'&count=1000&symbol='+encodeURIComponent(sym));
          return p;
        })(),
        fetchJSON('/api/signals/markers?symbol='+encodeURIComponent(sym)+'&limit=50').then(m=>{ const clean=filterMarkersForSymbol(m,sym); setMarkersCache(clean,sym); return clean; }).catch(()=>window._signalMarkers||[])
      ])
    ]);
    const markers=filterMarkersForSymbol(rawMarkers,sym);
    if(wrap) wrap.classList.remove('loading');
    if(!prices||!prices.length){
      if(!wrap?.dataset.hasData) setChartState('error','ไม่มีข้อมูลกราฟ','ระบบยังไม่มีแท่งราคาของสัญลักษณ์นี้',true);
      return;
    }
    if(wrap) wrap.dataset.hasData='1';
    clearChartState();
    if(Array.isArray(markers)) window._signalMarkers=markers;
    drawLWChart(prices,markers,tf);
    const last=prices[prices.length-1], prev=prices[prices.length-2];
    const chg=prev?last.c-prev.c:0;
    const chgPct=prev?chg/prev.c*100:0;
    const pe=document.getElementById('tickerPrice');
    if(pe){
      pe.textContent=last.c.toFixed(2);
      pe.className='ph-price '+(chg>=0?'up':'down');
    }
    const ce=document.getElementById('tickerChg');
    if(ce){
      ce.textContent=`${chg>=0?'▲ +':'▼ −'}${Math.abs(chg).toFixed(2)} (${chgPct>=0?'+':''}${chgPct.toFixed(2)}%)`;
      ce.className='ph-change '+(chg>=0?'up':'down');
    }
    // C-9 (mockup): สูง/ต่ำช่วง 24 ชม. — คำนวณจากแท่งที่โหลดอยู่แล้ว (ไม่เพิ่ม request / network baseline คงเดิม)
    try{
      const tfSec={'1m':60,'5m':300,'15m':900,'30m':1800,'1h':3600,'4h':14400}[tf]||60;
      const n=Math.max(2,Math.floor(86400/tfSec));
      const win=(prices||[]).slice(-n);
      if(win.length){
        const hi=Math.max(...win.map(b=>b.h)), lo=Math.min(...win.map(b=>b.l));
        const hiEl=document.getElementById('pxDayHi'), loEl=document.getElementById('pxDayLo');
        if(hiEl){ hiEl.textContent=hi.toFixed(2); hiEl.classList.remove('skel'); }
        if(loEl){ loEl.textContent=lo.toFixed(2); loEl.classList.remove('skel'); }
      }
    }catch(e){}
    // C-9 (mockup): sym chip — ชื่อย่อ + label จาก symbols.json
    const short=sym.replace(/^frx/,'');
    const subEl=document.getElementById('symbolSub');
    const meta=symbolList.find(x=>x.symbol===sym);
    const label=meta?(meta.label||short).replace(short+' · ',''):short;
    if(subEl) subEl.textContent=label;
    updatePriceHeroSymbol(sym, meta?.label || label);
    const badge=document.getElementById('symbolBadge'); if(badge) badge.textContent=short;
    // status bar
    const sSym=document.getElementById('statusSym'); if(sSym) sSym.textContent=sym;
    const sTs=document.getElementById('statusTs'); if(sTs) sTs.textContent=new Date().toLocaleTimeString('th-TH');
    const tTitle=document.getElementById('chartTitle');
    if(tTitle){ const meta=symbolList.find(s=>s.symbol===sym); tTitle.textContent=(meta?meta.label+' — ':'')+'Candlestick'; }
    // C-8: watermark กลางกราฟตามซิมโบลจริง (จางมาก ไม่กวนกราฟ)
    try{ lwChart&&lwChart.applyOptions({watermark:{text:(sym||'').replace(/^frx/,'')}}); }catch(e){}
  }catch(e){
    const wrap=document.getElementById('lwWrap');
    wrap?.classList.remove('loading');
    if(!wrap?.dataset.hasData) setChartState('error','โหลดกราฟไม่สำเร็จ','ตรวจสอบการเชื่อมต่อแล้วลองใหม่อีกครั้ง',true);
    /* สถานะ global ถูกอัปเดตใน refreshLoop.js หลังทุก group จบ */
  }
}

if (typeof document !== 'undefined') {
  document.addEventListener('chart:retry', () => refreshPrice(true));
}

export { refreshPrice };
