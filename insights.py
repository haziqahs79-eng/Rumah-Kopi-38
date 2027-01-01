"""Owner reporting. Monetary values stay in integer sen until displayed."""
import calendar, json, io, html
from datetime import datetime,timedelta
from collections import Counter
from statistics import median
from reportlab.pdfgen import canvas
from reportlab.lib.colors import HexColor
from reportlab.lib.utils import simpleSplit
from store import MYT,minutes

def period(d,mode):
    if mode=='Week':
        start=d-timedelta(days=d.weekday())
        return start,start+timedelta(days=7)
    if mode=='Month':
        start=d.replace(day=1)
        return start,start+timedelta(days=calendar.monthrange(d.year,d.month)[1])
    return d,d+timedelta(days=1)

def rm(n):
    return f'RM {n/100:,.2f}'

def summarize(rows,d,mode):
    start,end=period(d,mode)
    labels=([f'{i:02}:00' for i in range(24)] if mode=='Day' else
            [(start+timedelta(days=i)).strftime('%a' if mode=='Week' else '%d') for i in range((end-start).days)])
    sales=[0]*len(labels)
    counts=[0]*len(labels)
    statuses=Counter()
    products=Counter()
    channels=Counter()
    delays=[]
    units=paid=0
    for row in rows:
        t=datetime.fromisoformat(row['submitted_at']).astimezone(MYT)
        if not start<=t.date()<end:continue
        i=t.hour if mode=='Day' else (t.date()-start).days
        counts[i]+=1
        statuses[row['status']]+=1
        channels[row['service_type']]+=1
        if row['status']=='Cancelled':continue
        if row['accepted_at']:delays.append(minutes(row['submitted_at'],row['accepted_at']))
        if not row['paid_at']:continue
        paid+=1
        sales[i]+=row['total_cents']
        for item in json.loads(row['items']):
            products[item['name']]+=item['qty']
            units+=item['qty']
    n=sum(counts)
    total=sum(sales)
    peak=labels[counts.index(max(counts))] if n else '—'
    if n and mode=='Month':peak+=' '+start.strftime('%b')
    cards=[('Paid sales',rm(total),f'{paid} confirmed orders'),('Orders',str(n),f'{statuses["Cancelled"]} cancelled'),
           ('Average paid order',rm(total/paid) if paid else '—',f'{units} items sold'),
           ('Median to accept',f'{median(delays):.1f} min' if delays else '—',f'{len(delays)} timed orders')]
    panels=[('Most ordered items','Paid units',products.most_common(5)),
            ('Service mix','All orders',[(k,channels[k]) for k in ('Dine-in','Takeaway')]),
            ('Order status','All orders',[(k,statuses[k]) for k in ('Submitted','Accepted','Preparing','Ready','Served','Cancelled')])]
    return dict(cards=cards,panels=panels,labels=labels,sales=sales,counts=counts,mode=mode,
                dates=f'{start:%d %b %Y}' if mode=='Day' else f'{start:%d %b %Y} – {end-timedelta(days=1):%d %b %Y}',
                peak=peak,n=n,pending=n-paid-statuses['Cancelled'],stamp=datetime.now(MYT).strftime('%d %b %Y  %H:%M MYT'))

COLORS=['#f1ba77','#79dcc4','#98bbff','#c7acff']
def chart_title(s):
    return 'Paid sales by '+('hour' if s['mode']=='Day' else 'day')

def dashboard(s):
    esc=html.escape
    out='<div class="bi38"><div class="k38">'
    for i,(title,value,detail) in enumerate(s['cards']):
        out+=f'<div style="--accent:{COLORS[i]}"><small>{title}</small><b>{value}</b><span>{detail}</span></div>'
    out+='</div>'
    out+=f'<div class="plot38"><strong>{chart_title(s)} · RM</strong><span>Peak orders · {s["peak"]} &nbsp; / &nbsp; Awaiting payment · {s["pending"]}</span>'
    mx=max(s['sales']) or 100
    out+=f'<div class="axis38"><span>{mx/100:,.2f}</span><span>{mx/200:,.2f}</span><span>0</span></div><div class="bars38">'
    for i,(label,v,n) in enumerate(zip(s['labels'],s['sales'],s['counts'])):
        tick=label[:2] if s['mode']=='Day' else label
        out+=f'<div tabindex="0" aria-label="{label} {rm(v)} {n} orders" data-hint="{label} · {rm(v)} · {n} orders" style="--pos:{0 if i<5 else -100 if i>len(s["labels"])-6 else -50}%"><i style="height:{v/mx*100}%"></i><em>{tick}</em></div>'
    out+='</div></div><div class="panels38">'
    for i,(title,unit,rows) in enumerate(s['panels']):
        out+=f'<div style="--accent:{COLORS[i+1]}"><strong>{title}</strong><small>{unit}</small>'
        if not rows:out+='<p>No paid items in this period.</p>'
        for name,num in rows:
            pct=100*num/max(1,max(v for k,v in rows) if i==0 else s['n'])
            out+=f'<div class="line38"><b>{num}</b>{esc(name)}<div><i style="width:{pct}%"></i></div></div>'
        out+='</div>'
    return out+'</div></div>'

def report(s,demo):
    buf=io.BytesIO()
    c=canvas.Canvas(buf,pagesize=(960,660))
    c.setTitle('Rumah Kopi 38 | '+s['dates'])
    ink='#192738';gray='#485d70';teal='#087967';gold='#ad601f';blue='#315fa6'
    def box(x,y,w,h,bg='#ffffff',radius=12):
        c.setFillColor(HexColor(bg));c.roundRect(x,660-y-h,w,h,radius,fill=1,stroke=0)
    def txt(x,y,msg,size=11,color=ink,bold=False,align='left',limit=900):
        face='Helvetica-Bold' if bold else 'Helvetica'
        while c.stringWidth(msg,face,size)>limit and size>7:size-=.5
        c.setFont(face,size);c.setFillColor(HexColor(color))
        {'left':c.drawString,'right':c.drawRightString,'center':c.drawCentredString}[align](x,660-y,msg)
    box(0,0,960,660,'#eef2f6',0);box(0,0,960,87,ink,0)
    txt(26,31,'RUMAH KOPI 38    /    OWNER ANALYTICS',11,'#f5c48a',True)
    txt(26,65,s['dates'],23,'#ffffff',True)
    txt(934,32,('DEMO   /   ' if demo else '')+s['mode'].upper()+'   /   NOVA',12,'#83e2ca',True,'right')
    txt(934,62,'Generated '+s['stamp'],11,'#ffffff',False,'right')
    for i,(title,val,detail) in enumerate(s['cards']):
        x=24+230*i
        box(x,100,222,88)
        txt(x+14,121,title.upper(),10,gray,True)
        txt(x+14,153,val,23,[gold,teal,blue,ink][i],True,limit=194)
        txt(x+14,174,detail,10,gray)
    box(24,200,912,174)
    txt(40,225,chart_title(s)+'  /  RM',14,ink,True)
    txt(919,225,f'Peak orders   {s["peak"]}     |     Awaiting payment   {s["pending"]}',11,gray,False,'right')
    mx=max(s['sales']) or 100
    for i in range(3):
        y=344-i*46
        box(102,y,814,.7,'#d2dee6',0)
        txt(96,y+3,f'{mx*i/200:,.2f}',9,gray,False,'right',65)
    w=814/len(s['sales'])
    for i,(label,v) in enumerate(zip(s['labels'],s['sales'])):
        x=102+w*(i+.5);h=92*v/mx
        if v:box(x-min(w*.32,26),344-h,min(w*.64,52),h,teal,min(3,h/2))
        txt(x,361,label[:2] if s['mode']=='Day' else label,9,gray,False,'center')
    if not any(s['sales']):txt(505,284,'No paid sales in this period',12,gray,True,'center')
    for i,(title,unit,rows) in enumerate(s['panels']):
        x=[24,403,656][i];w=[369,243,280][i]
        box(x,386,w,209)
        txt(x+14,412,title,14,ink,True);txt(x+14,429,unit,10,gray)
        if not rows:txt(x+14,462,'No paid items in this period.',11,gray)
        for j,(name,v) in enumerate(rows):
            y=450+j*(25 if i else 30)
            txt(x+14,y,name,10,ink,False,limit=w-68)
            txt(x+w-14,y,str(v),11,ink,True,'right')
            pct=v/max(1,max(v for k,v in rows) if not i else s['n'])
            box(x+14,y+6,w-28,5,'#e8edf3',2)
            if v:box(x+14,y+6,(w-28)*pct,5,[teal,blue,gold][i],2)
    txt(25,619,'Based on order submission time in Malaysia. Paid sales exclude cancelled orders. Average paid order = paid sales / confirmed, non-cancelled orders.',10,gray)
    txt(25,638,'Median to accept measures submission to staff acceptance for timed, non-cancelled orders. Counter payments are confirmed manually. Refunds are not tracked.',10,gray)
    c.showPage()
    if s.get('extra'):
        box(0,0,960,660,'#eef2f6',0);box(0,0,960,90,ink,0)
        txt(26,30,'RUMAH KOPI 38    /    '+('DEMO    /    ' if demo else '')+'PERFORMANCE & FEEDBACK',12,'#f5c48a',True)
        txt(26,66,s['dates'],24,'#ffffff',True)
        txt(930,60,'Previous period   '+s['previous'],12,'#ffffff',False,'right')
        for idx,(label,value) in enumerate(s['extra']):
            x=24+308*(idx%3);y=119+116*(idx//3)
            box(x,y,296,103);txt(x+17,y+30,label,12,gray,True)
            txt(x+17,y+76,value,27,[gold,blue,teal][idx//3],True,limit=260)
        txt(26,495,'Paid sales by '+('hour' if s['mode']=='Day' else 'day')+'   /   RM',14,ink,True)
        for idx,(label,val) in enumerate(zip(s['labels'],s['sales'])):
            x=26+115*(idx%8);y=525+23*(idx//8)
            txt(x,y,label,10,gray);txt(x+99,y,f'{val/100:,.2f}',10,teal,True,'right',64)
        txt(26,633,'Feedback uses response dates. Sales use submission dates. The previous period is complete even when the current period is in progress. A dash means insufficient data.',10,gray)
        c.showPage()
    c.save()
    return buf.getvalue()
