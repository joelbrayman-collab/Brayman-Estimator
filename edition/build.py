"""Rebuild from the archived, self-contained HTML, preserving embedded assets and worksheet."""
import re, subprocess
from html import escape as e
from pathlib import Path
from chapters import contractor,supplier
base='4540c609d2419c1b9babb3777791abeb961aabb8'
root=Path(__file__).resolve().parents[1]
css="""
.vstart{display:flex;gap:calc(var(--u)*.8);flex-wrap:wrap}
.cover .vdirect{background:transparent;color:white;box-shadow:inset 0 0 0 1px var(--gold2)}
.cover .vdirect:hover{color:var(--navy);background:var(--gold2)}
#app.flow .vstart .start{font-size:15px;padding:12px 13px;min-height:44px}
.vpage .kicker{color:#825a0b}
.vpage .brief{font-size:calc(var(--u)*1.7);line-height:1.42;color:#3c5064}
.vrow{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:calc(var(--u)*1.3);margin:calc(var(--u)*2.1) 0}
.vcell{background:#f3f5f8;border-top:calc(var(--u)*.31) solid var(--gold);padding:calc(var(--u)*1.65);border-radius:4px}
.vcell:last-child{background:var(--navy);color:white}
.vcell .marker{font-size:calc(var(--u)*1.34);font-weight:700;color:#825a0b;letter-spacing:.04em}
.vcell:last-child .marker{color:var(--gold2)}
.vcell h3{font:700 calc(var(--u)*1.92)/1.18 Serif,Georgia,serif;color:inherit;margin:calc(var(--u)*.7) 0}
.vcell p,.vnote{font-size:calc(var(--u)*1.44);line-height:1.42;color:inherit}
.vnote{border-left:4px solid var(--gold);padding-left:1em;font-weight:500}
#forecast .marker,#approval .marker{font-size:calc(var(--u)*2.15)}
.vtoc{float:right;border:1px solid #b7c4d0;border-radius:24px;padding:.45em .92em;background:var(--navy);color:white;font:600 calc(var(--u)*1.36) Plex,sans-serif;cursor:pointer}
.vnav{display:flex;flex-wrap:wrap;gap:calc(var(--u)*.58);margin-top:auto;padding-top:calc(var(--u)*1)}
.vnav button,.vnav a{font:600 calc(var(--u)*1.17) Plex,sans-serif;border:1px solid #b7c4d0;border-radius:6px;background:#fff;color:var(--navy);text-decoration:none;padding:.58em .75em;cursor:pointer}
.vnav button:hover,.vnav a:hover{background:var(--stone)}
.vnav a{background:var(--gold2);border-color:transparent}
#app.flow .vrow{grid-template-columns:1fr;gap:14px}
#app.flow .vcell p,#app.flow .vnote,#app.flow .brief{font-size:17px}
#app.flow .vnav button,#app.flow .vnav a,#app.flow .vtoc{font-size:15px;min-height:44px}
#app.flow .vtoc{display:block;float:none;margin:8px 0}
#app.flow .vnav{margin-top:18px}
#app.flow .capline .tag{white-space:normal}
#app.flow .vpage{overflow-wrap:anywhere}
@media print{.vnav,.vtoc{display:none!important}}
"""
def spread(entry,items):
 _,key,label,title,intro,steps,note=entry
 cells=''.join(f'<div class="vcell"><div class="marker">{e(a)}</div><h3>{e(b)}</h3><p>{e(c)}</p></div>' for a,b,c in steps)
 nav=''.join(f'<button data-go="{r[1]}">{e(r[2])}</button>' for r in items if r!=entry) if key=='v2' else '<button data-go="v2">V2 overview</button>'
 nav+='<a href="https://training.calibraytai.com/training/signin" target="_blank" rel="noopener">Open Practice ↗</a>'
 return f'''<section class="pg vpage" id="{key}" data-label="V2 · {e(label)}"><div class="pad">
<div class="kicker">CalibraytAI V2 · {e(label)}</div><h2>{e(title)}</h2>
<p class="brief">{e(intro)}</p><div class="vrow">{cells}</div><p class="vnote">{e(note)}</p>
<div class="vnav">{nav}</div><div class="folio"><span>V2 · {e(label)}</span><b>0</b></div></div></section>'''
pattern=r'<section class="pg [^"]*" id="([^"]+)".*?</section>'
def build(name,items):
 file='storybook/'+name+'/index.html'
 s=subprocess.check_output(['git','show',base+':'+file],cwd=root).decode()
 original=re.findall(pattern,s,re.S)
 assert set(x[0] for x in items)<=set(original)
 s=s.replace('</title>',' · V2</title>').replace('</style>',css+'</style>',1)
 s=s.replace('The Contractor Storybook</div>','The Contractor Storybook · V2</div>',1).replace('The CalibraytAI Storybook</div>','CalibraytAI V2</div>',1).replace('The CalibraytAI Supplier Opportunity</div>','CalibraytAI V2 · Supplier Opportunity</div>',1)
 s=s.replace('· October 2026</div>','· January 2027</div>').replace('<br>October 2026</div>','<br>January 2027</div>')
 s=s.replace('The application images are actual CalibraytAI V1 screens; the photographs show real construction work.', 'The V2 pages follow the current workflow. Earlier screen illustrations show the original layout.')
 s=s.replace('Actual CalibraytAI V1 screen','Original V1 screen').replace('Actual CalibraytAI screen','Original 2026 screen')
 s=s.replace('a version can be locked once it goes to the customer.', 'approval locks that version before the proposal is built.')
 s=s.replace('At closeout, CalibraytAI checks that nothing is left open, then closes the project with its full history:', 'Review outstanding orders before closing. Closure leaves open orders in place and keeps the project history:')
 s=s.replace('<button class="start" data-go="intro">Start reading ›</button>', '<div class="vstart"><button class="start" data-go="intro">Start reading ›</button><button class="start vdirect" data-go="v2">Explore V2 ›</button></div>',1)
 s=s.replace('The contractor signs it when placing it, and the supplier signs when it confirms the delivery it can make, or flags a problem before anything is loaded.', 'The contractor signs when placing the order. The supplier signs when confirming or flags a problem before loading.')
 s=s.replace('Both keep the same signed purchase order.', 'After confirmation both can refer to the signed order.')
 s=s.replace('CalibraytAI generates the contract from the accepted estimate','CalibraytAI generates the contract from the accepted proposal')
 s=s.replace('Not yet live.</b> Capabilities not yet live are labelled where they appear. Signing is built and tested and goes live with its next release.', 'V2 signing.</b> Review the signing record for orders, confirmations and agreed delivery changes. Concept illustrations describe proposed options.')
 s=s.replace('Signing on supplier orders, confirmations and delivery changes is built and tested and goes live with its next release. The online Supplier Economics Calculator is being prepared for stores.', 'Check the signing record for each agreement. The worksheet in this book uses illustrative assumptions.')
 s=s.replace('Everything in Parts 1 to 3 works in CalibraytAI V1 today, except Chapter 04 and anything marked Future integration.', 'Chapter 04 illustrates a proposed deck workflow. See the V2 counter example for post-frame quotations.')
 s=s.replace('Next · Proposed','Proposed deck workflow')
 s=s.replace('<span class="tag next">Next</span>','<span class="tag next">Proposed</span>')
 s=s.replace('Contents · Click any line to go there</div>', 'Contents · Choose a chapter</div>')
 def add(m):
  x=m[0]
  if m[1]=='contents':
   x=x.replace('<h2','<div><button class="vtoc" data-go="v2">Explore V2 →</button><h2',1).replace('</h2>','</h2></div>',1)
  return x+''.join(spread(item,items) for item in items if item[0]==m[1])
 s=re.sub(pattern,add,s,flags=re.S)
 ids=re.findall(pattern,s,re.S)
 assert len(ids)==len(set(ids))==len(original)+len(items)
 options={}
 for pos,label in re.findall(r'<option value="(\d+)" data-i="\d+">(.*?)</option>',s):
  options[ids.index(original[int(pos)])]=label
 for _,key,label,*_ in items:options[ids.index(key)]='V2 · '+e(label)
 menu=''.join(f'<option value="{i}" data-i="{i}">{label}</option>' for i,label in sorted(options.items()))
 s=re.sub(r'(<option value="">[^<]+</option>).*?</select>',lambda m:m[1]+menu+'</select>',s,count=1,flags=re.S)
 nums=iter(i+1 for i,section in enumerate(re.finditer(pattern,s,re.S)) if 'class="folio"' in section[0])
 s=re.sub(r'(<div class="folio"><span>[^<]*</span><b>)\d+</b>',lambda m:m[1]+str(next(nums))+'</b>',s)
 s=s.replace('e.target.tagName === "INPUT"', '["INPUT","SELECT","A"].includes(e.target.tagName) || (e.target.tagName==="BUTTON" && e.key===" ")')
 assert 'next release' not in s and 'V2 · '+items[0][2] in s
 from screens import current
 s=current(s,name,pattern)
 (root/file).write_text(s)
 print(name,len(ids))
build('contractor',contractor)
for folder,store in [('supplier-connection','the supplier’s desk'),('bmr-winchester','BMR Winchester'),('kbc','the KBC Pro Desk')]:
 build(folder,supplier(store))
