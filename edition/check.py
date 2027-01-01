from playwright.sync_api import sync_playwright
from pathlib import Path
import json,subprocess,re
import sys
out=Path(sys.argv[1])
out.mkdir(parents=True,exist_ok=True)
with sync_playwright() as pw:
 b=pw.chromium.launch()
 for f in sorted(Path('storybook').glob('*/index.html')):
  n=f.parent.name
  p=b.new_page(viewport=dict(width=1366,height=870))
  errors=[]
  p.on("pageerror",lambda e:errors.append(str(e)))
  p.goto(f.resolve().as_uri())
  p.evaluate("document.fonts.ready")
  assert not p.evaluate('Array.from(document.images).filter(i=>i.src && !i.naturalWidth).map(i=>i.alt)')
  p.add_style_tag(content='*{transition:none!important;animation:none!important}')
  ids=p.locator('.pg').evaluate_all('(ps)=>ps.map(p=>p.id)')
  assert p.evaluate('Array.from(document.querySelectorAll("[data-go]")).every(el=>document.getElementById(el.dataset.go))')
  p.locator('#cover .vdirect').click()
  assert p.locator('.pg.on').get_attribute('id')=='v2'
  p.locator('#jump').select_option('0')
  p.locator('#cover [data-go=intro]').click()
  assert p.locator('.pg.on').get_attribute('id')=='intro'
  p.locator('#jump').select_option(str(ids.index('contents')))
  p.locator('.vtoc').click()
  assert p.locator('.pg.on').get_attribute('id')=='v2'
  p.locator('#v2 .vnav button').first.click()
  assert p.locator('.vpage.on').count()==1
  if n!='contractor':
   p.locator('#jump').select_option(str(ids.index('calc1')))
   before=p.locator('output.co').all_text_contents()
   p.locator('#calc1 input.ci').first.fill('70')
   assert before!=p.locator('output.co').all_text_contents()
   p.reload();p.evaluate("document.fonts.ready");p.add_style_tag(content='*{transition:none!important;animation:none!important}')
  for width,height in [(320,700),(390,844),(820,1100),(1366,870)]:
   p.set_viewport_size(dict(width=width,height=height))
   p.evaluate('()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(()=>resolve(1))))')
   results=p.evaluate('''()=>Array.from(document.querySelectorAll('.pg')).map((pg,i)=>{
      show(i,true);
      const mobile=app.classList.contains("flow"),r=pg.getBoundingClientRect();
      let overflow=pg.scrollWidth-pg.clientWidth, lower=0,collision=0;
      const foot=pg.querySelector(".folio");
      for(const el of pg.querySelectorAll(".pad,.l,.calc,.ov")) if(!mobile) lower=Math.max(lower,el.scrollHeight-el.clientHeight);
      if(foot&&!mobile) for(const el of pg.querySelectorAll("p,h2,h3,button,.vnav,.toc,.card,.cols2,.split,.mean,.capline"))collision=Math.max(collision,el.getBoundingClientRect().bottom-foot.getBoundingClientRect().top);
      return [pg.id,overflow,lower,Math.round(collision)]
    })''')
   bad=[x for x in results if max(x[1:])>2]
   assert not bad,bad
   print(n,width,len(results),bad[:18],flush=True)
   (out/f'{n}-{width}.json').write_text(json.dumps(results))
   if width in (390,1366):
    for k in (['cover','v2','forecast'] if n=='contractor' else ['cover','v2']):
     p.evaluate('(i)=>show(i,true)',ids.index(k))
     p.screenshot(path=str(out/f'{n}-{width}-{k}.png'))
  assert not errors,errors
  p.set_viewport_size(dict(width=1600,height=1000))
  p.evaluate("document.fonts.ready")
  target=out/(n+'.pdf')
  p.pdf(path=str(target),width='1600px',height='1000px',print_background=True,prefer_css_page_size=True)
  count=int(re.search(r'Pages:\s+(\d+)',subprocess.check_output(['pdfinfo',target]).decode())[1])
  assert count==len(ids)
  text=subprocess.check_output(['pdftotext',target,'-']).decode().split('\f')
  for i,t in enumerate(text[:count]):
   if not t.strip():
    assert p.locator('#'+ids[i]+' img').count()>0,ids[i]
  assert 'Three calls' in text[ids.index('v2')] if n=='contractor' else 'Two requests' in text[ids.index('v2')]
  print('PDF',n,count,len(ids),flush=True)
  p.close()
 b.close()
