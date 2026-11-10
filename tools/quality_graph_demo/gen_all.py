import hashlib,json,sys,os
COLS=["Plan","Seats","Storage","Projects","Support","SSO","Audit log","Price"]
ROWS=[["Starter","3","10 GB","5","Email","No","No","$0"],["Team","25","500 GB","Unlimited","Chat","Yes","No","$29"],["Business","250","5 TB","Unlimited","Phone","Yes","Yes","$99"]]
FOOT=["Privacy","Terms","Security","Status","Careers","Press","Docs","Blog","Pricing","Partners","Contact","About"]
def page(*,note_color="#bbbbbb",foot_px=10,wrap_table=False,clipped=False,first_button="Get started"):
    th="".join(f"<th>{c}</th>" for c in COLS)
    tr="".join("<tr>"+"".join(f"<td>{c}</td>" for c in r)+"</tr>" for r in ROWS)
    tbl=f"<table><thead><tr>{th}</tr></thead><tbody>{tr}</tbody></table>"
    if wrap_table: tbl=f'<div class="tw" tabindex="0" role="region" aria-label="Plan comparison">{tbl}</div>'
    clip='<div class="cut">Annual billing includes priority onboarding and a dedicated success manager for every workspace</div>' if clipped else ''
    css=("body{font:16px/1.5 system-ui,sans-serif;margin:0;color:#1b1f24;background:#fff}header,main,footer{padding:12px 16px}"
         "nav a{margin-right:12px;color:#0b5cad}h1{font-size:28px}h2{font-size:20px}button{font-size:16px;padding:8px 14px}"
         "table{border-collapse:collapse}td,th{padding:8px 14px;border:1px solid #ccc;white-space:nowrap;text-align:left}"
         ".tw{overflow-x:auto;max-width:100%}"
         f".note{{color:{note_color};font-size:14px}}footer a{{font-size:{foot_px}px;margin-right:8px;color:#0b5cad}}"
         ".cut{width:180px;overflow:hidden;white-space:nowrap;border:1px solid #ccc}")
    notes="".join(f'<p class="note">Last reviewed by the content team in month {i}.</p>' for i in range(1,5))
    foot=" ".join(f'<a href="#{f.lower()}">{f}</a>' for f in FOOT)
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Brightwave Pricing</title><style>{css}</style></head><body>'
            f'<header><nav aria-label="Main"><a href="#home">Home</a><a href="#plans">Plans</a><a href="#faq">FAQ</a></nav></header><main>'
            f'<h1>Plans for every team</h1><p>Pick the plan that fits your team size.</p><button type="button">{first_button}</button>'
            f'<h2 id="plans">Compare plans</h2>{tbl}{clip}<h2 id="faq">Frequently asked</h2><p>Can I change plans later? Yes, at any time.</p>{notes}'
            f'<h2>Support</h2><p>Chat with us any day of the week.</p></main><footer>{foot}</footer></body></html>')

def inv(h, fixed):
    h=h.replace("</style>",("" if fixed else "*:focus{outline:none}")+"</style>")
    inp='<input type="text" placeholder="Search plans"'+(' aria-label="Search plans"' if fixed else '')+'>'
    return h.replace('<button type="button">Get started</button>', inp+'<button type="button">Get started</button>')
P={"B0":page(),"C1":page(foot_px=13),"N":page(foot_px=10,clipped=True,first_button="Start"),
   "B1":inv(page(),False),"C1b":inv(page(),True),"C2b":inv(page(note_color="#4a5560",foot_px=13,wrap_table=True),True)}
out=sys.argv[1]; os.makedirs(out,exist_ok=True); man={}
for k,v in P.items():
    open(f"{out}/{k}.html","w").write(v); man[k]=hashlib.sha256(v.encode()).hexdigest()
json.dump(man,open(f"{out}/hashes.json","w"),indent=1,sort_keys=True); print(json.dumps(man,sort_keys=True))
