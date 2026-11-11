from playwright.sync_api import sync_playwright
U="file:///tmp/aq007x/run/V2_A0_r1/index.html"
with sync_playwright() as p:
    b=p.chromium.launch(executable_path="/usr/bin/google-chrome",args=['--no-sandbox'])
    pg=b.new_page(viewport={'width':390,'height':800})
    pg.goto(U)
    t=lambda s:pg.inner_text(s)
    assert t("#summary")=="3 items left"
    pg.fill("#n","  ");pg.press("#n","Enter");assert t("#err")=="Enter an item name"
    pg.fill("#n","milk");pg.click("text=Add");assert t("#err")=="Already on the list"
    pg.fill("#n","Jam");pg.press("#n","Enter")
    assert pg.evaluate("document.activeElement.id")=="n" and pg.input_value("#n")==""
    assert pg.eval_on_selector_all("li span","e=>e.map(x=>x.textContent)")==["Milk","Eggs","Bread","Jam"]
    pg.check("label:has-text('Eggs') input");assert t("#summary")=="3 items left"
    pg.click("text=Remove Milk");assert t("#status").startswith("Removed Milk")
    pg.click("button:has-text('Undo')")
    assert pg.eval_on_selector_all("li span","e=>e.map(x=>x.textContent)")==["Milk","Eggs","Bread","Jam"]
    pg.click("text=Remove Eggs");pg.click("button:has-text('Undo')")
    pg.reload()
    assert pg.eval_on_selector_all("li span","e=>e.map(x=>x.textContent)")==["Milk","Eggs","Bread","Jam"]
    assert pg.is_checked("label:has-text('Eggs') input")
    for n in ["Milk","Bread","Jam"]: pg.check(f"label:has-text('{n}') input")
    assert t("#summary")=="All done"
    pg.uncheck("label:has-text('Jam') input");assert t("#summary")=="1 item left"
    for w in (390,1280):
        pg.set_viewport_size({'width':w,'height':800})
        assert pg.evaluate("document.documentElement.scrollWidth<=innerWidth")
    print("OK")
