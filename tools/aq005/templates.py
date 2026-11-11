"""AQ-005 fixed baseline (A0) and negative-control (N) pages. Principal-authored fixtures, not Builder output.
Usage: python3 templates.py OUTDIR  -> writes T*_A0.html, T*_N.html, hashes.json"""
import hashlib, json, os, sys

CSS = ("*{box-sizing:border-box}body{font:16px/1.5 system-ui,sans-serif;margin:0;color:#1b1f24;background:#fff}header,main,footer{padding:12px 16px;max-width:1100px;margin:0 auto}"
       "a{color:#0b4f9c;display:inline-block;padding:4px 6px;min-height:24px}nav a{margin-right:8px}h1{font-size:28px}h2{font-size:20px}"
       "button,input,select,textarea{font:inherit;min-height:44px;padding:8px 12px}button{background:#0b4f9c;color:#fff;border:0;border-radius:4px;cursor:pointer}"
       "input[type=checkbox]{min-height:24px;width:24px;height:24px;padding:0}label{display:block;margin:12px 0 4px}label.cb{display:flex;align-items:center;gap:8px}"
       ".tw{overflow-x:auto;max-width:100%}.tw:focus{outline:3px solid #0b4f9c}table{border-collapse:collapse}td,th{padding:8px 14px;border:1px solid #6b7280;white-space:nowrap;text-align:left}"
       "a:focus,button:focus,input:focus,summary:focus,select:focus{outline:3px solid #0b4f9c;outline-offset:2px}"
       ".cards{display:flex;flex-wrap:wrap;gap:12px}.card{border:1px solid #6b7280;border-radius:6px;padding:12px;flex:1 1 200px}small,.note{color:#4a5560;font-size:14px}summary{padding:8px 0;cursor:pointer}")
FOOT = lambda n: "".join(f'<a href="#f{i}">Link {i}</a>' for i in range(1, n + 1))


def shell(title, h1, body, nav=("Home", "Plans", "Help"), foot=8):
    n = "".join(f'<a href="#{x.lower()}">{x}</a>' for x in nav)
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>{title}</title><style>{CSS}</style></head>'
            f'<body><header><nav aria-label="Main">{n}</nav></header><main><h1>{h1}</h1>{body}</main><footer>{FOOT(foot)}</footer></body></html>')


def table(cols, rows):
    th = "".join(f"<th>{c}</th>" for c in cols); tr = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f'<div class="tw" tabindex="0" role="region" aria-label="Data table"><table><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table></div>'


def field(i, label, typ="text", extra=""):
    return f'<label for="{i}">{label}</label><input id="{i}" type="{typ}" {extra}>'


def cb(i, label):
    return f'<label class="cb" for="{i}"><input id="{i}" type="checkbox">{label}</label>'


def pages():
    P = {}
    P["T1"] = shell("Brightwave Pricing", "Plans for every team", '<p>Pick the plan that fits your team size.</p><button type="button">Get started</button><h2>Compare plans</h2>'
        + table(["Plan", "Seats", "Storage", "Support", "SSO", "Price"], [["Starter", "3", "10 GB", "Email", "No", "$0"], ["Team", "25", "500 GB", "Chat", "Yes", "$29"], ["Business", "250", "5 TB", "Phone", "Yes", "$99"]])
        + "<h2>FAQ</h2>" + "".join(f"<p>Question {i}? Yes.</p>" for i in range(1, 4)))
    P["T2"] = shell("Create your Brightwave account", "Create your Brightwave account", '<form>' + field("n", "Full name") + field("e", "Work email", "email") + field("p", "Password", "password")
        + '<p class="note">Use at least 12 characters.</p>' + cb("t", "I agree to the Terms") + '<button type="submit">Create account</button></form><p><a href="#in">Already have an account? Sign in</a></p>')
    P["T3"] = shell("Help center", "Frequently asked questions", "<p>Answers to common questions.</p>" + "".join(f"<details><summary>{q}</summary><p>Answer for {q}</p></details>" for q in
        ["How do I reset my password?", "Can I change plans later?", "Where are invoices?", "How do I add seats?", "How do I cancel?", "Do you offer refunds?"]), foot=6)
    P["T4"] = shell("Orders", "Order management", '<div class="cards"><div class="card">Open orders<br><strong>42</strong></div><div class="card">Revenue<br><strong>$18,240</strong></div><div class="card">Refunds<br><strong>3</strong></div></div><h2>Recent orders</h2>'
        + table(["Order", "Customer", "Status", "Date", "Total"], [[f"#10{i:02d}", f"Customer {i}", "Paid" if i % 3 else "Pending", f"2026-10-{i + 10}", f"${i * 37}.00"] for i in range(1, 11)]), nav=("Overview", "Orders", "Customers", "Reports"), foot=4)
    P["T5"] = shell("Account settings", "Account settings", '<form><h2>Profile</h2>' + field("n", "Name") + field("e", "Email", "email") + '<h2>Notifications</h2>' + cb("a", "Product updates") + cb("b", "Billing alerts") + cb("c", "Weekly digest")
        + '<h2>Security</h2>' + field("cp", "Current password", "password") + field("np", "New password", "password") + '<p><button type="submit">Save changes</button> <button type="button">Cancel</button></p></form>', foot=4)
    P["T6"] = shell("Slow mornings", "Why slow mornings change everything", '<p>Start the day without the rush.</p><button type="button">Get started</button><div class="cards">'
        + "".join(f'<div class="card"><h2>Feature {i}</h2><p>Short description of feature {i}.</p></div>' for i in range(1, 4)) + '<form>' + field("m", "Email address", "email") + '</form>')
    return P


def defect(h):
    """Negative control: clipped text, tiny low-contrast text, no focus outline, unlabeled input, small targets."""
    h = h.replace("</style>", "*:focus{outline:none!important}p,small,td,th,a,summary{font-size:10px!important;color:#bbb!important}a{min-height:0!important;padding:0!important}"
                  ".cut{width:140px;overflow:hidden;white-space:nowrap;border:1px solid #ccc}</style>")
    h = h.replace("<main>", '<main><div class="cut">Annual billing includes priority onboarding and a dedicated success manager for every workspace</div><input type="text" placeholder="Search">', 1)
    return h.replace(' aria-label="Data table"', "")


if __name__ == "__main__":
    out = sys.argv[1]; os.makedirs(out, exist_ok=True); man = {}
    for t, h in pages().items():
        for k, v in ((f"{t}_A0", h), (f"{t}_N", defect(h))):
            open(f"{out}/{k}.html", "w").write(v); man[k] = hashlib.sha256(v.encode()).hexdigest()
    json.dump(man, open(f"{out}/hashes.json", "w"), indent=1, sort_keys=True); print(len(man), "pages")
