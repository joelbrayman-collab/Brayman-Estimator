"""Embed unmodified Chromium screenshots of CalibraytAI e4098d134 with disposable fixtures."""
from pathlib import Path
import re,base64,hashlib,json
root=Path(__file__).parent
def current(s,name,pattern):
 contractor=name=='contractor'
 bmr=name=='bmr-winchester'
 prefix={'kbc':'kbc','supplier-connection':'yard','bmr-winchester':'bmr','contractor':''}[name]
 if contractor:
  rows=['home','today site','project','drawing','stairs2','bmrtake','entry','routing','version quoteview','contract signing','calendar','change','close','forecasted']
  opening={1:'home',2:'today',8:'routing',11:'week',13:'close'}
 elif bmr:
  rows=['bmrhub','bmrpo bmrmobile','bmrdash','- bmrtake','quote','bmrmove','concrete weather','demand','stock']
  opening={1:'bmrphone',2:'bmrmobile',3:'bmrdash',7:'concrete',9:'stock'}
 else:
  rows=['-',prefix+'take',prefix+'account',prefix+'hub '+prefix+'phone',prefix+'reply',prefix+'po '+prefix+'mobile',prefix+'move',prefix+'dash',prefix+'returned','supplierlogin']
  opening={4:prefix+'phone',6:prefix+'mobile',7:prefix+'move',8:prefix+'dash'}
 targets={'ch%ds'%i:v.split() for i,v in enumerate(rows,1) if v!='-'}
 if contractor:targets.update(cal2=['week','mine'],cal3=['appt'],cal4=['day','today','connection'])
 targets.update({'ch%d'%i:[v] for i,v in opening.items()})
 if not contractor:targets['end']=['-']*(2 if name in ['kbc','bmr-winchester'] else 1)+[prefix+'hub']
 manifest={}
 def render(m):
  key=m[1]
  if key not in targets:return m[0]
  seq=iter(targets.pop(key))
  def image(match):
   asset=next(seq)
   if asset=='-':return match[0]
   data=(root/'screens'/(asset+'.jpg')).read_bytes()
   manifest.setdefault(key,[]).append([asset,hashlib.sha256(data).hexdigest()])
   return 'src="data:image/jpeg;base64,'+base64.b64encode(data).decode()+'"'
  page=re.sub(r'src="data:image/[^"]+"',image,m[0])
  assert list(seq)==[],key
  if key=='end' or re.fullmatch('ch[0-9]+',key):
   page=page.replace('<div class="r"><img','<div class="r vdisplay"><img',1)
   page=re.sub('<div class="credit"[^>]*>.*?</div>','',page)
   page=re.sub('alt="(?:A builder reviewing[^"]*)?" style="object-position:[^"]*"','alt="V2 workflow example"',page)
   page=re.sub('alt="A builder reviewing[^"]*"','alt="CalibraytAI V2 Supplier Hub"',page)
  return page
 s=re.sub(pattern,render,s,flags=re.S)
 assert not targets,targets
 (root/(name+'.json')).write_text(json.dumps(manifest,indent=2)+'\n')
 s=s.replace('</style>','''.pg .r.vdisplay{position:relative;background:linear-gradient(140deg,#f8f4e9,#dbe5ed);overflow:hidden}
.pg .r.vdisplay img{position:absolute!important;inset:0!important;margin:auto!important;width:auto!important;height:auto!important;max-width:91%!important;max-height:89%!important;object-fit:contain!important;object-position:center!important;border:4px solid #132b45;border-radius:12px;box-shadow:0 12px 28px #0d213443}
</style>''',1)
 for a,b in [
 ('Earlier screen illustrations show the original layout.','The screens show V2 with fictional records.'),
 ('Original V1 screen','CalibraytAI V2 screen'),('Original 2026 screen','CalibraytAI V2 screen'),
 ('Actual sketch and CalibraytAI V1 screen','Actual sketch and V2 takeoff'),
 ('Illustration, not a CalibraytAI V1 screen','Proposed illustration'),
 ('the Harbour Lane and Nair Basement work for every crew, with company appointments below.','Harbour Lane work and appointments across the company.'),
 ('his crew’s work, his appointments, and his personal Dentist appointment with its lock.','his site visit, order review and planning appointments.'),
 ('Field Today for Alex','Field Today for Kevin'),
 ('A priced change order: adding a second pool gate','A priced change order for a pantry pocket door on another job'),
 ('Project work, final walkthrough and punch list','Closeout review with a supplier delivery still open'),
 ('Estimated versus actual, from the project’s own records','Forecast profit on the siding job after committed costs'),
 ('The estimate version, and the customer construction estimate it produces','The siding estimate and its customer proposal'),
 ('BMR Winchester (synthetic) moves a delivery; the agreed date stands until the contractor accepts','BMR Winchester reviews a weather delay before accepting a new delivery date'),
 ('The contractor’s view of a project’s supplier requests: the quote, the order and the agreed delivery','The contractor tracks the quote and the order awaiting delivery confirmation'),
 ('The returned quote on the contractor’s project, recorded and approved before the order is placed','The returned quote on the contractor’s project before an order is placed'),
 ('The Chapter 01 and 02 photographs are the author’s own. Phones showing actual CalibraytAI screens were added to the Chapter 01, 02 and 11 photographs. Other photographs','The software views come from CalibraytAI V2. Construction photographs'),
 ]:s=s.replace(a,b)
 s=re.sub(r'Every application image is an actual CalibraytAI (?:V1 )?screen, captured (?:on \d+ |in )October 2026 (?:with synthetic data only|from a synthetic company)','Screens captured in CalibraytAI V2 use fictional records from several jobs',s)
 for i in opening:
  s=re.sub(r"(<tr><td>Chapter %02d</td><td[^>]*>)[^<]*</td>"%i,r'\g<1>CalibraytAI V2</td>',s)
 assert 'V1 screen' not in s and 'original layout' not in s
 return s
