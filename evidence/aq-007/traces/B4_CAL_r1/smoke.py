from playwright.sync_api import sync_playwright
with sync_playwright() as p:
    b=p.chromium.launch(executable_path='/usr/bin/google-chrome',args=['--no-sandbox'])
    pg=b.new_page(viewport={'width':390,'height':800}); pg.goto('file:///tmp/aq007x/run/B4_CAL_r1/index.html')
    L=lambda t:pg.get_by_label(t,exact=True)
    assert L('Email').is_disabled() and L('Digest frequency').is_disabled() and L('From').is_disabled()
    L('Enable notifications').check()
    assert L('Email').is_enabled() and L('Digest frequency').is_disabled()
    L('Email').check(); assert L('Digest frequency').is_enabled() and L('Email address').is_visible()
    assert not L('Phone number').is_visible()
    L('Email address').fill('bad'); pg.click('#save'); pg.wait_for_timeout(100)
    assert pg.inner_text('#error')=='Enter a valid email address'; assert pg.evaluate('document.activeElement.id')=='emailAddr'
    L('Email address').fill('a@b.co'); L('SMS').check(); L('Phone number').fill('123'); pg.click('#save'); pg.wait_for_timeout(100)
    assert pg.inner_text('#error')=='Enter a valid phone number'
    L('Phone number').fill('555-123-4567'); L('Quiet hours').check(); L('To').fill('22:00'); pg.click('#save'); pg.wait_for_timeout(100)
    assert pg.inner_text('#error')=='Choose different start and end times'
    L('To').fill('06:00'); pg.click('#save'); assert pg.inner_text('#status')=='Settings saved' and pg.inner_text('#error')==''
    L('Enable notifications').uncheck(); assert L('Email').is_disabled() and not L('Email address').is_visible()
    pg.click('#save'); assert pg.inner_text('#status')=='Settings saved'
    L('Enable notifications').check(); assert L('Email').is_checked() and L('Email address').input_value()=='a@b.co' and L('To').input_value()=='06:00'
    assert pg.evaluate('document.documentElement.scrollWidth<=innerWidth')
    pg.click('#reset'); assert not L('Email').is_checked() and L('Digest frequency').input_value()=='Daily' and L('To').input_value()=='07:00' and pg.inner_text('#status')==''
    print('OK'); b.close()
