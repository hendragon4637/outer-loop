from playwright.sync_api import sync_playwright
U="file:///tmp/aq007x/run/S3_A0_r1/index.html"
with sync_playwright() as p:
    b=p.chromium.launch(executable_path="/usr/bin/google-chrome",args=["--no-sandbox"])
    for w in (390,1280):
        pg=b.new_page(viewport={"width":w,"height":800}); pg.goto(U)
        assert pg.evaluate("document.documentElement.scrollWidth<=innerWidth"),w
        txt=lambda:pg.inner_text("#list")
        print(w,pg.inner_text("#servings"),txt().replace("\n"," | "))
        pg.click("#dec"); print(pg.inner_text("#servings"),txt().replace("\n"," | "))
        pg.click("#dec"); pg.click("#dec"); print(txt().replace("\n"," | "), pg.is_disabled("#dec"))
        pg.reload(); print("reload",pg.inner_text("#servings"))
        pg.focus("#inc"); pg.keyboard.press("End"); print(pg.inner_text("#servings"),pg.is_disabled("#inc"))
        pg.focus("#dec"); pg.keyboard.press("Home"); print(pg.inner_text("#servings"),pg.is_disabled("#dec"))
        pg.click("#reset"); print(pg.inner_text("#servings"))
        pg.click("#dec");pg.click("#dec");pg.click("#dec")
        print(pg.inner_text("#list").replace("\n"," | "))
    b.close()
