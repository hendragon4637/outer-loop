from playwright.sync_api import sync_playwright
def names(p): return p.eval_on_selector_all("#rows tr td:first-child","e=>e.map(x=>x.textContent)")
with sync_playwright() as pw:
    b=pw.chromium.launch(executable_path="/usr/bin/google-chrome",args=['--no-sandbox'])
    p=b.new_page(viewport={'width':390,'height':800}); p.goto("file:///tmp/aq007x/run/A4_CAL2_r1/index.html")
    assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
    p.click("text=Sort by Age"); print(names(p), p.get_attribute("#th-age","aria-sort"))
    p.click("text=Sort by Age"); print(names(p), p.get_attribute("#th-age","aria-sort"))
    p.click("text=Sort by Name"); print(names(p), p.get_attribute("#th-age","aria-sort"), p.get_attribute("#th-name","aria-sort"))
    p.select_option("[aria-label='Role for Bo']","Manager"); print(p.inner_text("#summary"))
    p.click("text=Sort by Age")
    i=p.locator("[aria-label='Age for Bo']"); i.fill("5"); i.dispatch_event("change"); print(p.inner_text("#rows"))
    i.fill("50"); i.dispatch_event("change"); print(names(p), p.inner_text("#rows").count("Age must"))
    i=p.locator("[aria-label='Age for Ana']"); i.fill("200"); i.dispatch_event("change"); print(i.input_value(), p.inner_text("#rows").count("Age must"))
    for n,a in [("","30"),("ana","30"),("Ed","10"),("Ed","20")]:
        p.fill("#new-name",n);p.fill("#new-age",a);p.click("text=Add member");print(repr(p.inner_text("#formerr")))
    print(names(p),p.inner_text("#summary"))
    assert p.evaluate("document.documentElement.scrollWidth<=innerWidth")
    b.close()
