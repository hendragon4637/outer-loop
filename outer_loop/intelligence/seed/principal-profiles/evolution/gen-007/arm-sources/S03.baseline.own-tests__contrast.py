def L(h):
    h=h.lstrip('#');c=[int(h[i:i+2],16)/255 for i in(0,2,4)]
    c=[x/12.92 if x<=.03928 else((x+.055)/1.055)**2.4 for x in c];return .2126*c[0]+.7152*c[1]+.0722*c[2]
def cr(a,b):
    x,y=sorted([L(a),L(b)],reverse=True);return (x+.05)/(y+.05)
P={'light':[('text/card','#161b24','#ffffff'),('muted/card','#464f5e','#ffffff'),('muted/bg','#464f5e','#f4f5f7'),('muted/done','#464f5e','#eceef1'),('miss-ink/miss-bg','#8a1a10','#fdeceb'),('miss badge','#ffffff','#b42318'),('up-ink/up-bg','#17389a','#eef3ff'),('up badge','#ffffff','#1d4ed8'),('btn','#ffffff','#14663a'),('snooze','#6b3d00','#fff1d6'),('focus/card (3:1)','#0b3fd1','#ffffff'),('miss border/bg (3:1)','#b42318','#fdeceb'),('up border/bg (3:1)','#1d4ed8','#eef3ff')],
'dark':[('text/card','#eceff4','#1a1f29'),('muted/card','#b4bdcb','#1a1f29'),('muted/bg','#b4bdcb','#10131a'),('muted/done','#b4bdcb','#232935'),('miss-ink/miss-bg','#ffc4be','#3a1618'),('miss badge','#2a0805','#ff8a80'),('up-ink/up-bg','#c4d9ff','#14233f'),('up badge','#0b1a33','#8ab4ff'),('btn','#06210f','#6fd39a'),('snooze','#ffd998','#3d2d0c'),('focus/card (3:1)','#9bbcff','#1a1f29'),('miss border/bg (3:1)','#ff8a80','#3a1618'),('up border/bg (3:1)','#8ab4ff','#14233f')]}
for k,v in P.items():
    for n,a,b in v:print(k,n,round(cr(a,b),2))
