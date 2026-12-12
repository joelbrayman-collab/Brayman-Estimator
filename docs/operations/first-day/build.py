"""Build Ben's First Day: one interactive page (bens-first-day.html, a single file Ben can open offline) and the print
copy (bens-first-day.pdf) from the same content.

    python capture.py <office address>            # screens of the released code on a synthetic office -> shots/
    python build.py <shots folder> <label> <commit> <out folder> [--final]

Without --final the page and PDF carry a DRAFT banner (Gate 2 and the change-order release not yet checked).
Logos are transparent PNGs placed straight on the page: dark-surface variants on navy, light variants on white.
"""
from __future__ import annotations
import base64, io, json, sys
from pathlib import Path
from PIL import Image
from content import PARTS, STATUS, ADDRESS

ROOT = Path(__file__).resolve().parents[3]
BR = ROOT / "app" / "static" / "branding"

def b64(path: Path, width: int, q=80, png=False) -> str:
    im = Image.open(path)
    if png:
        im = im.convert("RGBA"); im.thumbnail((width, width * 2)); buf = io.BytesIO(); im.save(buf, "PNG"); mime = "image/png"
    else:
        im = im.convert("RGB")
        if im.width > width: im = im.resize((width, int(im.height * width / im.width)))
        buf = io.BytesIO(); im.save(buf, "JPEG", quality=q, optimize=True); mime = "image/jpeg"
    return f"data:{mime};base64," + base64.b64encode(buf.getvalue()).decode()

CSS = """
:root{--navy:#1F3A5F;--navy2:#162b47;--gold:#C79A2B;--ink:#1c2430;--mute:#5b6676;--line:#dfe4ea;--ok:#1e8e4e;--bg:#f6f7f9}
*{box-sizing:border-box}html{scroll-behavior:smooth}
body{margin:0;font:18px/1.55 "IBM Plex Sans",-apple-system,"Segoe UI",Helvetica,Arial,sans-serif;color:var(--ink);background:var(--bg)}
.mono{font-family:ui-monospace,Menlo,monospace;background:#eef1f5;padding:1px 6px;border-radius:5px;word-break:break-all}
aside{position:fixed;inset:0 auto 0 0;width:310px;background:var(--navy);color:#fff;overflow:auto;padding:20px 18px 40px}
aside img.logo{display:block;width:150px;margin:0 0 6px}
aside .sub{font-size:13px;color:#c9d3e0;margin:0 0 16px}
.bar{height:10px;background:rgba(255,255,255,.18);border-radius:6px;overflow:hidden;margin:6px 0 4px}
.bar i{display:block;height:100%;width:0;background:var(--gold);transition:width .3s}
aside .count{font-size:14px;color:#e5ebf3;margin-bottom:14px}
aside h4{margin:18px 0 6px;font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:var(--gold)}
aside a{display:flex;gap:10px;align-items:flex-start;color:#fff;text-decoration:none;padding:7px 8px;border-radius:8px;font-size:15px;line-height:1.3}
aside a:hover,aside a.on{background:rgba(255,255,255,.12)}
aside a .dot{flex:0 0 20px;height:20px;border-radius:50%;border:2px solid rgba(255,255,255,.55);margin-top:1px;font-size:13px;text-align:center;line-height:16px}
aside a.done .dot{background:var(--ok);border-color:var(--ok)}
aside .btns{margin-top:22px;display:flex;gap:8px;flex-wrap:wrap}
aside button{background:transparent;color:#fff;border:1px solid rgba(255,255,255,.5);border-radius:8px;padding:8px 12px;font:inherit;font-size:14px;cursor:pointer}
aside button:hover{background:rgba(255,255,255,.12)}
main{margin-left:310px;padding:0 0 80px}
.cover{background:#fff;padding:44px 56px 36px;border-bottom:6px solid var(--gold)}
.cover .logos{display:flex;gap:36px;align-items:center;flex-wrap:wrap}.cover .logos img{height:64px}
.cover h1{font-size:46px;line-height:1.1;margin:26px 0 8px;color:var(--navy)}
.cover p{max-width:760px;margin:8px 0;color:var(--ink)}
.cover .meta{color:var(--mute);font-size:14px;margin-top:18px}
.draft{background:#fff4d6;border:2px solid var(--gold);border-radius:10px;padding:12px 16px;margin:18px 0;max-width:820px;font-size:16px}
.how{max-width:820px;margin:22px 0 0;display:grid;grid-template-columns:repeat(3,1fr);gap:12px}
.how div{background:var(--bg);border-radius:10px;padding:12px 14px;font-size:15px}
section.part>h2{margin:0;padding:34px 56px 6px;font-size:32px;color:var(--navy)}
section.part>.intro{padding:0 56px 8px;color:var(--mute)}
article.step{margin:22px 56px;background:#fff;border:1px solid var(--line);border-radius:16px;padding:26px 30px;box-shadow:0 1px 3px rgba(20,40,70,.06)}
article.step.done{border-color:var(--ok)}
article.step h3{margin:0 0 4px;font-size:25px;color:var(--navy);display:flex;gap:12px;align-items:center;flex-wrap:wrap}
.sid{background:var(--gold);color:#fff;border-radius:8px;font-size:14px;font-weight:700;padding:2px 10px;letter-spacing:.04em}
.badge{background:#fde8e8;color:#9b1c1c;border:1px solid #f3b4b4;border-radius:8px;font-size:13px;font-weight:700;padding:2px 10px}
.donebadge{display:none;background:var(--ok);color:#fff;border-radius:8px;font-size:13px;font-weight:700;padding:2px 10px}
article.step.done .donebadge{display:inline-block}
ol.do{list-style:none;counter-reset:n;padding:0;margin:16px 0}
ol.do li{counter-increment:n;display:flex;gap:14px;align-items:flex-start;padding:10px 12px;border-radius:12px;cursor:pointer;user-select:none}
ol.do li:hover{background:#f3f6fa}
ol.do li .box{flex:0 0 34px;height:34px;border-radius:50%;border:3px solid var(--navy);color:var(--navy);font-weight:700;display:flex;align-items:center;justify-content:center;font-size:16px}
ol.do li .box:before{content:counter(n)}
ol.do li.on .box{background:var(--ok);border-color:var(--ok);color:#fff}
ol.do li.on .box:before{content:"✓";font-size:20px}
ol.do li.on .txt{color:#5b6676}
.txt{padding-top:3px}
figure{margin:18px 0 6px;text-align:center}
figure img{max-width:100%;border:1px solid var(--line);border-radius:10px;box-shadow:0 2px 8px rgba(20,40,70,.12)}
figure.phone img{max-width:300px}
figcaption{font-size:13px;color:var(--mute);margin-top:6px}
.tip,.note{border-radius:10px;padding:12px 16px;margin:14px 0 0;font-size:16px}
.tip{background:#eef4fb;border-left:5px solid var(--navy)}
.note{background:#fdecec;border-left:5px solid #c0392b}
.next{margin-top:16px;display:flex;justify-content:flex-end}
.next a{background:var(--navy);color:#fff;text-decoration:none;border-radius:10px;padding:10px 18px;font-size:16px}
table.status{border-collapse:collapse;width:calc(100% - 112px);margin:16px 56px;background:#fff;border-radius:12px;overflow:hidden;font-size:16px}
table.status td{padding:11px 16px;border-bottom:1px solid var(--line)}
td.ok{color:var(--ok);font-weight:700}td.no{color:#9b1c1c;font-weight:700}
.foot{padding:24px 56px;color:var(--mute);font-size:13px}
@media (max-width:900px){aside{position:static;width:auto}main{margin-left:0}.how{grid-template-columns:1fr}article.step,section.part>h2,section.part>.intro,.cover{margin-left:12px;margin-right:12px;padding-left:16px;padding-right:16px}table.status{margin:12px;width:auto}}
@media print{
 @page{size:Letter;margin:14mm}
 body{font-size:12.5px;background:#fff}aside,.btns,.next{display:none!important}main{margin:0}
 .cover{padding:0 0 14px;border:0;border-bottom:4px solid var(--gold)}.cover h1{font-size:34px}
 section.part{break-before:page}.cover+section.part{break-before:auto}
 section.part>h2{padding:0 0 4px;font-size:22px}section.part>.intro{padding:0 0 4px}
 article.step{margin:10px 0;padding:12px 16px;box-shadow:none;break-inside:avoid;border-color:var(--line)!important}
 article.step h3{font-size:16px}ol.do{margin:8px 0}ol.do li{padding:3px 4px;break-inside:avoid}
 ol.do li .box{flex:0 0 22px;height:22px;font-size:11px;border-width:2px}
 ol.do li.on .box{background:#fff;border-color:var(--navy);color:var(--navy)}ol.do li.on .box:before{content:counter(n);font-size:11px}ol.do li.on .txt{color:var(--ink)}
 figure{margin:8px 0 2px}figure img{max-height:300px;box-shadow:none}figure.phone img{max-height:340px;max-width:none}
 .tip,.note{font-size:11.5px;padding:6px 10px;margin-top:8px}.donebadge{display:none!important}
 table.status{width:100%;margin:8px 0;font-size:12px}.how{margin-top:10px}.how div{font-size:11.5px}.draft{font-size:12px}.foot{padding:12px 0}
}
"""

JS = """
(function(){
 var KEY='calibraytai-bens-first-day-v2',S={};
 try{S=JSON.parse(localStorage.getItem(KEY)||'{}')||{}}catch(e){S={}}
 function save(){try{localStorage.setItem(KEY,JSON.stringify(S))}catch(e){}}
 var steps=[].slice.call(document.querySelectorAll('article.step'));
 function paint(){
  var total=0,done=0;
  steps.forEach(function(st){
   var id=st.id,items=[].slice.call(st.querySelectorAll('ol.do li')),n=0;
   items.forEach(function(li,i){var on=!!S[id+'.'+i];li.classList.toggle('on',on);if(on)n++});
   var d=items.length>0&&n===items.length;st.classList.toggle('done',d);
   var link=document.querySelector('aside a[href="#'+id+'"]');if(link){link.classList.toggle('done',d);link.querySelector('.dot').textContent=d?'✓':''}
   total++;if(d)done++;
  });
  document.getElementById('fill').style.width=(total?100*done/total:0)+'%';
  document.getElementById('count').textContent=done+' of '+total+' steps done';
 }
 steps.forEach(function(st){[].slice.call(st.querySelectorAll('ol.do li')).forEach(function(li,i){
  li.addEventListener('click',function(){var k=st.id+'.'+i;S[k]=!S[k];if(!S[k])delete S[k];save();paint()});
 })});
 document.getElementById('reset').addEventListener('click',function(){if(confirm('Start again? This clears every green check on this computer.')){S={};save();paint()}});
 document.getElementById('print').addEventListener('click',function(){window.print()});
 var links=[].slice.call(document.querySelectorAll('aside a[href^="#"]'));
 if('IntersectionObserver' in window){new IntersectionObserver(function(es){es.forEach(function(e){if(e.isIntersecting){links.forEach(function(l){l.classList.toggle('on',l.getAttribute('href')==='#'+e.target.id)})}})},{rootMargin:'-20% 0px -70% 0px'}).observe&&steps.forEach(function(s){});}
 var io=('IntersectionObserver' in window)?new IntersectionObserver(function(es){es.forEach(function(e){if(e.isIntersecting){links.forEach(function(l){l.classList.toggle('on',l.getAttribute('href')==='#'+e.target.id)})}})},{rootMargin:'-20% 0px -70% 0px'}):null;
 if(io)steps.forEach(function(s){io.observe(s)});
 paint();
})();
"""

def build(shots: Path, label: str, commit: str, out: Path, final: bool) -> None:
    cache = {}
    def shot(stem):
        if stem in cache: return cache[stem]
        p = shots / f"{stem}.png"
        if not p.exists(): raise SystemExit(f"Missing screenshot {p.name}")
        phone = stem.startswith(("20-", "21-", "22-"))
        cache[stem] = (b64(p, 440 if phone else 1000), phone); return cache[stem]
    logo_dark_cal = b64(BR / "calibraytai-logo-v1-dark.png", 420, png=True)
    logo_dark_bc = b64(BR / "brayman-construction-logo-dark.png", 420, png=True)
    logo_cal = b64(BR / "calibraytai-logo-v2.png", 520, png=True)
    logo_bc = b64(BR / "brayman-construction-logo.png", 520, png=True)
    nav, body = [], []
    for part in PARTS:
        nav.append(f"<h4>{part['title']}</h4>")
        sec = [f"<section class='part' id='{part['key']}'><h2>{part['title']}</h2><div class='intro'>{part['intro']}</div>"]
        steps = part["steps"]
        for i, st in enumerate(steps):
            st['label'] = f"{part['key'][1]}-{i+1}"
            sid = "s" + st["id"]
            nav.append(f"<a href='#{sid}'><span class='dot'></span><span>{st['label']} · {st['title']}</span></a>")
            lis = "".join(f"<li><span class='box'></span><span class='txt'>{t}</span></li>" for t in st["do"])
            fig = ""
            if st.get("shot"):
                src, phone = shot(st["shot"])
                fig = f"<figure class='{'phone' if phone else ''}'><img src='{src}' alt='Screen for {st['title']}'><figcaption>What you should see. The gold outline shows where to click.</figcaption></figure>"
            note = f"<div class='note'><b>Heads up:</b> {st['status_note']}</div>" if st.get("status_note") else ""
            badge = "<span class='badge'>PART NOT WORKING YET</span>" if st.get("status_note") else ""
            tip = f"<div class='tip'><b>Stuck?</b> {st['tip']}</div>" if st.get("tip") else ""
            nxt = ""
            if i + 1 < len(steps): nxt = f"<div class='next'><a href='#s{steps[i+1]['id']}'>Next step ↓</a></div>"
            sec.append(f"<article class='step' id='{sid}'><h3><span class='sid'>STEP {st['label']}</span>{st['title']} {badge}<span class='donebadge'>DONE ✓</span></h3>"
                       f"<ol class='do'>{lis}</ol>{fig}{note}{tip}{nxt}</article>")
        sec.append("</section>"); body.append("".join(sec))
    rows = "".join(f"<tr><td>{a}</td><td class='{'ok' if b.startswith('Works') else 'no'}'>{b}</td></tr>" for a, b in STATUS)
    nav.append("<h4>Check</h4><a href='#status'><span class='dot'></span><span>What works today</span></a>")
    status = f"<section class='part' id='status'><h2>What works today, and what does not yet</h2><div class='intro'>We checked every step in this guide against the live platform. These are the parts that are not finished. Please do not worry if you see them missing.</div><table class='status'>{rows}</table></section>"
    banner = "" if final else "<div class='draft'><b>DRAFT.</b> Checked against the live platform on 12 Dec 2026. Gate 2 (the Living Project P&amp;L) and the newest change-order release are still being finished, so those pages will change. Do not send until the final check.</div>"
    cover = f"""<div class='cover'><div class='logos'><img src='{logo_bc}' alt='Brayman Construction'><img src='{logo_cal}' alt='CalibraytAI'></div>
<h1>Ben's First Day</h1><p><b>Your step-by-step guide to CalibraytAI.</b> Do the steps in order. Click a circle each time you finish a step and it turns green. Your place is saved on this computer.</p>
{banner}<div class='how'><div><b>Click</b> means press with the mouse on your Mac.</div><div><b>Tap</b> means touch the screen on your iPhone.</div><div><b>Bold words</b> are written exactly that way on the screen. A <b style='color:#C79A2B'>gold box</b> in a picture shows where to click.</div></div>
<p class='meta'>Platform address: <span class='mono'>{ADDRESS}</span> · Checked on the live platform release {commit[:7]} · {label}. If this guide and the screen ever disagree, the screen is right. Tell Joel.</p></div>"""
    side = f"""<aside><img class='logo' src='{logo_dark_bc}' alt='Brayman Construction'><img class='logo' src='{logo_dark_cal}' alt='CalibraytAI'><p class='sub'>Ben's First Day</p>
<div class='bar'><i id='fill'></i></div><div class='count' id='count'></div>{''.join(nav)}<div class='btns'><button id='print'>Print or save as PDF</button><button id='reset'>Start again</button></div></aside>"""
    html = f"<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>Ben's First Day · CalibraytAI</title><style>{CSS}</style></head><body>{side}<main>{cover}{''.join(body)}{status}<div class='foot'>Brayman Construction · CalibraytAI · Ben's First Day v2 · {label}</div></main><script>{JS}</script></body></html>"
    out.mkdir(parents=True, exist_ok=True)
    (out / "bens-first-day.html").write_text(html, encoding="utf-8")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path="/usr/bin/google-chrome", headless=True)
        pg = b.new_page(); pg.set_content(html); pg.wait_for_timeout(500)
        pg.pdf(path=str(out / "bens-first-day.pdf"), format="Letter", print_background=True, margin={"top": "12mm", "bottom": "14mm", "left": "12mm", "right": "12mm"},
               display_header_footer=True, header_template="<span></span>",
               footer_template=f"<div style='font-size:8px;width:100%;text-align:center;color:#777'>Brayman Construction · CalibraytAI · Ben's First Day v2 · page <span class='pageNumber'></span> of <span class='totalPages'></span></div>")
        b.close()

if __name__ == "__main__":
    a = [x for x in sys.argv[1:] if x != "--final"]
    if len(a) != 4: raise SystemExit(__doc__)
    build(Path(a[0]), a[1], a[2], Path(a[3]), "--final" in sys.argv)
