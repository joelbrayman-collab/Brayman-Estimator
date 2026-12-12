"""Screens for Ben's First Day manual: a local synthetic office running the released code. Gold outline marks what to click."""
import sys, json
from playwright.sync_api import sync_playwright
B=sys.argv[1] if len(sys.argv)>1 else "http://127.0.0.1:5055"
OUT="shots/"
def hl(pg, sel, nth=0):
    loc=pg.locator(sel).nth(nth)
    loc.evaluate("e=>{e.style.outline='4px solid #C79A2B';e.style.outlineOffset='3px';e.style.boxShadow='0 0 0 8px rgba(199,154,43,.30)';}")
def snap(pg,name,full=False,clip_h=None):
    pg.wait_for_timeout(300)
    if clip_h: pg.screenshot(path=OUT+name+".png",clip={"x":0,"y":0,"width":pg.viewport_size["width"],"height":clip_h})
    else: pg.screenshot(path=OUT+name+".png",full_page=full)
def login(pg):
    pg.goto(B+"/login"); pg.fill("input[name=email]","ben.first-day@example.invalid"); pg.fill("input[name=password]","Synthetic-ben-first-day-1"); pg.click("button[type=submit]"); pg.wait_for_load_state()
with sync_playwright() as p:
    b=p.chromium.launch(executable_path="/usr/bin/google-chrome",headless=True)
    # sign-in (signed out)
    pg=b.new_context(viewport={"width":1100,"height":640}).new_page(); pg.goto(B+"/login"); pg.wait_for_timeout(400)
    pg.get_by_text("Skip").first.click() if pg.get_by_text("Skip").count() and pg.get_by_text("Skip").first.is_visible() else None
    pg.wait_for_timeout(600); hl(pg,"button[type=submit]"); snap(pg,"01-sign-in",clip_h=560)
    pg=b.new_context(viewport={"width":1280,"height":820}).new_page(); login(pg)
    pg.goto(B+"/"); hl(pg,"a:has-text('Attention')"); snap(pg,"02-home-attention")
    pg.goto(B+"/"); hl(pg,"a[data-admin-gear]"); snap(pg,"03-gear")
    pg.goto(B+"/"); pg.locator("summary:has-text('Help')").first.click(); hl(pg,".contextual-help input.contextual-help-question"); snap(pg,"04-help-open")
    pg.goto(B+"/projects/"); hl(pg,"a:has-text('+ Start New Project')"); snap(pg,"05-projects-list",clip_h=520)
    pg.goto(B+"/projects/new"); snap(pg,"06-new-project",clip_h=820)
    # create project
    pg.locator("input[name=new_customer_name]").fill("Pat Synthetic Homeowner")
    pg.get_by_label("Project name").fill("Mill Pond Road deck (synthetic)")
    pg.locator("select[name=guided_project_type]").select_option(label="Custom project")
    pg.locator("[name=description]").first.fill("Backyard deck 12 by 16 ft") if pg.locator("[name=description]").count() else None
    pg.get_by_label("Street / civic address").fill("27 Mill Pond Road"); pg.get_by_label("City / town").fill("Merrickville"); pg.get_by_label("Province / state").fill("Ontario")
    pg.get_by_text("No drawings needed").first.click()
    pg.get_by_role("button",name="Create the project").click(); pg.wait_for_load_state()
    pg.goto(B+"/projects/1"); hl(pg,"a:has-text('Project Documents')"); hl(pg,"a:has-text('Project Calendar')"); snap(pg,"07-project-home",clip_h=800)
    pg.goto(B+"/projects/1"); pg.evaluate("document.querySelector('#ts-changes')&&document.querySelector('#ts-changes').scrollIntoView()"); snap(pg,"08-project-more",full=False)
    pg.goto(B+"/projects/1/documents"); snap(pg,"09-documents",clip_h=700)
    pg.goto(B+"/schedule?project_id=1"); hl(pg,"a:has-text('New Appointment')"); snap(pg,"10-calendar",clip_h=640)
    pg.goto(B+"/projects/1/guided/scope"); snap(pg,"11-price-scope",clip_h=800)
    pg.goto(B+"/project-controls/change-orders/new?project_id=1"); snap(pg,"12-change-order-form",clip_h=800)
    pg.goto(B+"/more"); hl(pg,"a:has-text('Change orders')"); snap(pg,"13-more",clip_h=900)
    pg.goto(B+"/projects/1/baseline"); snap(pg,"14-baseline",clip_h=600)
    pg.goto(B+"/time-and-money"); snap(pg,"15-time-money",clip_h=760)
    pg.goto(B+"/accounting/quickbooks-online"); snap(pg,"16-qbo",clip_h=700)
    pg.goto(B+"/settings/people"); hl(pg,"a:has-text('Add a person')"); snap(pg,"17-people",clip_h=520)
    pg.goto(B+"/getting-started"); snap(pg,"18-getting-started",clip_h=800)
    # phone
    pg=b.new_context(viewport={"width":390,"height":844},device_scale_factor=2).new_page(); login(pg)
    pg.goto(B+"/field/today"); pg.evaluate("document.querySelector('[data-field-prompt], .field-sms-prompt')&&0"); hl(pg,"a:has-text('My Hours')"); snap(pg,"20-field-today")
    pg.goto(B+"/field/receipt"); hl(pg,"text=Take Photo of Receipt"); snap(pg,"21-field-receipt")
    pg.goto(B+"/field/choose/job_update"); snap(pg,"22-field-job-update")
    b.close()
print("done")
