def L(h):
    h=h.lstrip('#');c=[int(h[i:i+2],16)/255 for i in (0,2,4)]
    c=[x/12.92 if x<=.03928 else ((x+.055)/1.055)**2.4 for x in c];return .2126*c[0]+.7152*c[1]+.0722*c[2]
def cr(a,b):
    x,y=sorted([L(a),L(b)],reverse=True);return (x+.05)/(y+.05)
P={'light':[('text/bg','#1a1f24','#f4f5f7'),('muted/surface','#46515c','#ffffff'),('muted/bg','#46515c','#f4f5f7'),('missed text/tint','#6e0f0a','#fdecea'),('missed badge','#ffffff','#b3261e'),('upcoming badge','#ffffff','#0b4f8a'),('snoozed badge','#ffffff','#5b3a8c'),('done badge','#ffffff','#4a5560'),('primary btn','#ffffff','#0b5cad'),('outline btn/surface','#0b5cad','#ffffff'),('muted/missed tint','#6e0f0a','#fdecea'),('muted on done bg','#46515c','#eceff2'),('status bar','#f4f5f7','#1a1f24')],
'dark':[('text/bg','#e9edf1','#0f1318'),('muted/surface','#aeb9c4','#1a2027'),('muted/bg','#aeb9c4','#0f1318'),('missed text/tint','#ffd8d4','#3a1613'),('missed badge','#3b0a07','#ff8f86'),('upcoming badge','#0a2540','#8ab8f0'),('snoozed badge','#25173d','#c9b3f0'),('done badge','#10151a','#aeb9c4'),('primary btn','#0a2540','#8ab8f0'),('outline btn/surface','#8ab8f0','#1a2027'),('muted on done bg','#aeb9c4','#171c22'),('status bar','#0f1318','#e9edf1')]}
for k,v in P.items():
    for n,a,b in v:
        r=cr(a,b);print(f'{k:5} {n:22} {r:5.2f}  {"PASS" if r>=4.5 else "FAIL"}')
