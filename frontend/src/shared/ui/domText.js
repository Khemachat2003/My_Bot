// helper เขียนข้อความ/คลาสลง element
// ย้ายจาก index.html เดิม (_archive/index.legacy.html) บรรทัด 1951–1955 แบบ move-only

/* ═══════ RENDER ═══════ */
// Phase 2.2 (skeleton): renderStat/elTextCls เขียนทับ className ทั้งชุด → .skel หายเอง
// elText แตะแค่ textContent → ต้องถอด .skel เองเพื่อเคลียร์ skeleton เมื่อข้อมูลจริงมาถึง
function renderStat(el,val,cls){ if(!el) return; el.textContent=val; el.className='val'+(cls?' '+cls:''); }
function elText(id,v){ const el=document.getElementById(id); if(el){ el.textContent=v; el.classList.remove('skel'); } return el; }
function elTextCls(id,v,cls){ const el=elText(id,v); if(el) el.className=cls; return el; }


export { elText, elTextCls, renderStat };
