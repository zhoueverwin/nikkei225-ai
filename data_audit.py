"""Generate a standalone HTML data richness audit with year×quarter grid."""
from pipeline.db import get_connection
from pathlib import Path
import json

conn = get_connection()
companies = conn.execute("SELECT id, name, sector FROM companies ORDER BY id").fetchall()
YEARS = [2021, 2022, 2023, 2024, 2025, 2026]

def yq(d):
    if not d: return None, None
    try: y, m = int(d[:4]), int(d[5:7]); return y, (m - 1) // 3 + 1
    except: return None, None

rows = []
for c in companies:
    code = c["id"]
    prices = conn.execute("SELECT COUNT(*),MIN(date),MAX(date) FROM stock_prices WHERE company_id=?", (code,)).fetchone()
    docs = conn.execute("SELECT doc_type,filing_date FROM documents WHERE company_id=?", (code,)).fetchall()
    fin = conn.execute("SELECT COUNT(*) FROM financial_data WHERE company_id=?", (code,)).fetchone()[0]
    rep = conn.execute("SELECT COUNT(*) FROM reports WHERE company_id=? AND tier='free'", (code,)).fetchone()[0]
    cal = conn.execute("SELECT COUNT(*) FROM earnings_calendar WHERE company_id=?", (code,)).fetchone()[0]
    grids = {"kessan": {}, "yuho": {}, "quarterly": {}, "hanki": {}}
    ir = 0
    for d in docs:
        y, q = yq(d["filing_date"])
        if y not in YEARS: continue
        k = f"{y}-Q{q}"
        dt = d["doc_type"]
        if dt == "kessan_tanshin": grids["kessan"][k] = grids["kessan"].get(k, 0) + 1
        elif dt == "yuho": grids["yuho"][k] = grids["yuho"].get(k, 0) + 1
        elif dt == "quarterly_report": grids["quarterly"][k] = grids["quarterly"].get(k, 0) + 1
        elif dt == "hanki_report": grids["hanki"][k] = grids["hanki"].get(k, 0) + 1
        else: ir += 1
    rows.append({"code": code, "name": c["name"], "sector": c["sector"] or "",
                 "prices": prices[0] or 0, "pmin": prices[1] or "", "pmax": prices[2] or "",
                 "kessan": grids["kessan"], "yuho": grids["yuho"], "quarterly": grids["quarterly"],
                 "hanki": grids["hanki"], "fin": fin, "ir": ir, "report": rep, "cal": cal})
conn.close()

# Build static header HTML in Python (avoids JS quote escaping issues)
def th(label, sort_key=None, rowspan=2, extra=""):
    onclick = f' onclick="sortBy(\'{sort_key}\')"' if sort_key else ""
    return f'<th rowspan="{rowspan}"{onclick}{extra}>{label}</th>'

header_row1 = (
    th("コード", "code") + th("銘柄名", "name") + th("セクター", "sector") +
    th("スコア", "score") + th("株価数", "prices") + th("価格期間") +
    "".join(
        ('<th colspan="4">' if i == 0 else '<th colspan="4" class="yr-sep">') + str(y) + '</th>'
        for i, y in enumerate(YEARS)
    ) +
    th("IR開示", "ir") + th("AIレポート", "report") + th("決算予定", "cal")
)
header_row2 = "".join(
    ('<th class="yr-sep">' if (qi == 0 and yi > 0) else '<th>') + f'Q{q}</th>'
    for yi, y in enumerate(YEARS)
    for qi, q in enumerate([1, 2, 3, 4])
)
header_html = f"<tr>{header_row1}</tr><tr>{header_row2}</tr>"

data_js = json.dumps(rows, ensure_ascii=False)
years_js = json.dumps(YEARS)

out = Path(__file__).parent / "data_audit.html"
out.write_text(f"""<!DOCTYPE html>
<html lang="ja">
<head><meta charset="UTF-8"><title>Data Audit — Nikkei 225</title>
<style>
*{{box-sizing:border-box;margin:0;padding:0}}
html,body{{height:100%;overflow:hidden}}
body{{font-family:-apple-system,sans-serif;font-size:11px;background:#f5f5f5;color:#1a1a1a;display:flex;flex-direction:column}}
#top{{flex-shrink:0}}
h1{{padding:14px 20px 2px;font-size:15px;font-weight:700}}
.meta{{padding:2px 20px 10px;color:#888;font-size:10px}}
.ctrl{{padding:8px 20px;display:flex;gap:10px;flex-wrap:wrap;align-items:center;background:white;border-bottom:1px solid #e5e5e5}}
.ctrl input,.ctrl select{{border:1px solid #ccc;border-radius:4px;padding:4px 8px;font-size:11px}}
.ctrl input{{width:180px}}
.sum{{padding:8px 20px;display:flex;gap:10px;flex-wrap:wrap;flex-shrink:0}}
.stat{{background:white;border:1px solid #e5e5e5;border-radius:6px;padding:7px 12px}}
.sv{{font-size:17px;font-weight:700}}.sl{{font-size:9px;color:#888;margin-top:1px}}
.wrap{{flex:1;overflow:auto;padding:0 20px 20px}}
table{{border-collapse:collapse;margin-top:6px;font-size:10px}}
thead{{position:sticky;top:0;z-index:50}}
th{{background:#2d3748;color:white;padding:5px 4px;text-align:center;font-size:9px;font-weight:700;cursor:pointer;white-space:nowrap}}
th:hover{{background:#4a5568}}
th.yr-sep{{border-left:2px solid #718096}}
td{{padding:3px 3px;border-bottom:1px solid #f0f0f0;text-align:center;white-space:nowrap}}
td.yr-sep{{border-left:2px solid #e2e8f0}}
td.l{{text-align:left;padding:3px 6px}}
tr:hover td{{background:#f8f9ff!important}}
.dot{{display:inline-block;width:15px;height:15px;border-radius:3px;font-size:9px;line-height:15px;font-weight:700}}
.ok{{background:#059669;color:white}}.warn{{background:#f59e0b;color:white}}.none{{background:#f0f0f0;color:#bbb}}
.badge{{display:inline-block;border-radius:3px;padding:1px 6px;font-weight:700;font-size:10px}}
.leg{{padding:5px 20px;display:flex;gap:14px;font-size:10px;color:#555;align-items:center}}
.ld{{display:inline-block;width:12px;height:12px;border-radius:2px;margin-right:3px;vertical-align:middle}}
</style></head>
<body>
<div id="top">
<h1>Nikkei 225 — Data Richness Audit</h1>
<div class="meta" id="meta"></div>
<div class="ctrl">
  <input type="text" id="search" placeholder="銘柄 / コード / セクター">
  <select id="secF"><option value="">全セクター</option></select>
  <select id="showF">
    <option value="all">全銘柄</option>
    <option value="no_report">AIレポートなし</option>
    <option value="no_fin">財務データなし</option>
    <option value="no_kessan">決算短信なし</option>
  </select>
  <select id="viewF">
    <option value="kessan">決算短信</option>
    <option value="yuho">有報</option>
    <option value="quarterly">四半期報告書</option>
    <option value="hanki">半期報告書</option>
  </select>
  <span id="cnt" style="color:#888;font-size:10px;margin-left:auto"></span>
</div>
</div>
<div class="leg">
  <span><span class="ld" style="background:#059669"></span>あり (2+)</span>
  <span><span class="ld" style="background:#f59e0b"></span>1件</span>
  <span><span class="ld" style="background:#f0f0f0;border:1px solid #ddd"></span>なし</span>
</div>
<div class="sum" id="sum"></div>
<div class="wrap"><table>
<thead>{header_html}</thead>
<tbody id="tb"></tbody>
</table></div>
<script>
const D={data_js};
const YRS={years_js};
function sc(r){{let s=0;if(r.prices>0)s++;if(Object.keys(r.kessan).length)s++;if(Object.keys(r.yuho).length+Object.keys(r.quarterly).length)s++;if(r.fin>0)s++;if(r.report>0)s++;if(r.cal>0)s++;return s;}}
function scC(s){{return['#fca5a5','#fca5a5','#fcd34d','#fcd34d','#86efac','#6ee7b7','#34d399'][s];}}
function dot(g,y,q){{const k=y+'-Q'+q,v=g[k]||0;if(v>=2)return'<span class="dot ok" title="'+v+'件">✓</span>';if(v===1)return'<span class="dot warn" title="1件">1</span>';return'<span class="dot none">·</span>';}}
let sCol='code',sDir=1;
function render(){{
  const q=document.getElementById('search').value.toLowerCase();
  const sec=document.getElementById('secF').value;
  const show=document.getElementById('showF').value;
  const view=document.getElementById('viewF').value;
  let rows=D.map(r=>Object.assign({{}},r,{{_s:sc(r)}}));
  if(q)rows=rows.filter(r=>r.code.includes(q)||r.name.includes(q)||r.sector.toLowerCase().includes(q));
  if(sec)rows=rows.filter(r=>r.sector===sec);
  if(show==='no_report')rows=rows.filter(r=>r.report===0);
  if(show==='no_fin')rows=rows.filter(r=>r.fin===0);
  if(show==='no_kessan')rows=rows.filter(r=>Object.keys(r.kessan).length===0);
  rows.sort(function(a,b){{
    var av=sCol==='score'?a._s:sCol==='prices'?a.prices:sCol==='ir'?a.ir:sCol==='report'?a.report:sCol==='cal'?a.cal:a[sCol];
    var bv=sCol==='score'?b._s:sCol==='prices'?b.prices:sCol==='ir'?b.ir:sCol==='report'?b.report:sCol==='cal'?b.cal:b[sCol];
    return(typeof av==='string'?av.localeCompare(bv,'ja'):(av||0)-(bv||0))*sDir;
  }});
  var tb=document.getElementById('tb');
  tb.innerHTML=rows.map(function(r){{
    var cells='';
    YRS.forEach(function(y,yi){{[1,2,3,4].forEach(function(q,qi){{
      var sep=qi===0&&yi>0?' yr-sep':'';
      cells+='<td class="'+sep+'">'+dot(r[view],y,q)+'</td>';
    }});}});
    var pr=r.pmin?r.pmin.slice(0,7)+'→'+r.pmax.slice(0,7):'—';
    return '<tr>'
      +'<td class="l" style="font-family:monospace;color:#888">'+r.code+'</td>'
      +'<td class="l" style="font-weight:500;max-width:130px;overflow:hidden;text-overflow:ellipsis" title="'+r.name+'">'+r.name+'</td>'
      +'<td class="l" style="color:#666;max-width:80px;overflow:hidden;text-overflow:ellipsis">'+r.sector+'</td>'
      +'<td><span class="badge" style="background:'+scC(r._s)+'">'+r._s+'/6</span></td>'
      +'<td style="color:#666">'+r.prices.toLocaleString()+'</td>'
      +'<td style="color:#888;font-size:9px">'+pr+'</td>'
      +cells
      +'<td style="color:#666">'+(r.ir||'—')+'</td>'
      +'<td>'+(r.report>0?'<span style="color:#059669;font-weight:700">✓</span>':'<span style="color:#dc2626">✗</span>')+'</td>'
      +'<td>'+(r.cal>0?'<span style="color:#059669">'+r.cal+'</span>':'<span style="color:#ccc">—</span>')+'</td>'
      +'</tr>';
  }}).join('');
  document.getElementById('cnt').textContent=rows.length+' / '+D.length+' 社';
}}
function sortBy(c){{if(sCol===c)sDir*=-1;else{{sCol=c;sDir=(c==='code'||c==='name'||c==='sector')?1:-1;}}render();}}
var sel=document.getElementById('secF');
[...new Set(D.map(function(r){{return r.sector;}}).filter(Boolean))].sort(function(a,b){{return a.localeCompare(b,'ja');}}).forEach(function(s){{var o=document.createElement('option');o.value=s;o.textContent=s;sel.appendChild(o);}});
var nr=D.filter(function(r){{return r.report===0;}}).length;
var nf=D.filter(function(r){{return r.fin===0;}}).length;
var nk=D.filter(function(r){{return Object.keys(r.kessan).length===0;}}).length;
var full=D.filter(function(r){{return sc(r)===6;}}).length;
document.getElementById('sum').innerHTML='<div class="stat"><div class="sv">'+D.length+'</div><div class="sl">銘柄数</div></div><div class="stat"><div class="sv" style="color:#059669">'+full+'</div><div class="sl">完全 (6/6)</div></div><div class="stat"><div class="sv" style="color:#dc2626">'+nr+'</div><div class="sl">AIレポートなし</div></div><div class="stat"><div class="sv" style="color:#d97706">'+nf+'</div><div class="sl">財務データなし</div></div><div class="stat"><div class="sv" style="color:#d97706">'+nk+'</div><div class="sl">決算短信なし</div></div>';
document.getElementById('meta').textContent='生成: '+new Date().toLocaleString('ja-JP');
['secF','showF','viewF'].forEach(function(id){{document.getElementById(id).addEventListener('change',render);}});
document.getElementById('search').addEventListener('input',render);
render();
</script></body></html>""", encoding="utf-8")
print(f"Saved: {out}")
