from __future__ import annotations
import base64, html, io, json, os, secrets, uuid
from datetime import datetime
from pathlib import Path
from urllib.parse import urlencode, urlsplit, urlunsplit, parse_qsl

import qrcode
import floor, service
from datetime import timedelta
import streamlit as st
from store import Store, TABLE_STATES, ORDER_STATES, NEXT_STATE, MYT, now, local_time, minutes, money

ROOT = Path(__file__).resolve().parent
CONFIG = json.loads((ROOT / "cafe.json").read_text(encoding="utf-8"))
MENU_META = {m["id"]: m for m in CONFIG["menu"]}

CAFE = CONFIG["cafe_name"]
st.set_page_config(page_title=f"{CAFE} | NOVA QR", page_icon="☕", layout="wide", initial_sidebar_state="collapsed")

@st.cache_data(show_spinner=False)
def inline_picture(name):
    return "data:image/webp;base64,"+base64.b64encode((ROOT/"static"/name).read_bytes()).decode("ascii")

def picture(name):
    if st.get_option("server.enableStaticServing"):
        return f"./app/static/{name}"
    return inline_picture(name)

LOGO_URI=picture("logo.webp")

def setting(key, default=""):
    if key in os.environ: return os.environ[key]
    try: return st.secrets.get(key, default)
    except Exception: return default

def truthy(value):
    return str(value).lower().strip() in ("true","1","yes","on")

DEMO = truthy(setting("DEMO_MODE", CONFIG.get("prototype", True)))
STAFF_PASSWORD = str(setting("STAFF_PASSWORD", ""))
if len(STAFF_PASSWORD.strip()) < 12 or STAFF_PASSWORD.startswith("CHANGE_ME"): STAFF_PASSWORD = ""
APP_URL = str(setting("PUBLIC_APP_URL", ""))
DB_URL = str(setting("DATABASE_URL", ""))
DB_PATH = str(setting("DB_PATH", ROOT / "data" / "nova_v4.sqlite3"))

if not DEMO and (not DB_URL.strip() or not STAFF_PASSWORD):
    st.error("Pilot mode requires DATABASE_URL and a private STAFF_PASSWORD of at least 12 characters. Check Streamlit secrets.")
    st.stop()

@st.cache_resource
def connect_store(path, url, cfg_text):
    store = Store(path, url)
    store.init(json.loads(cfg_text))
    return store

try:
    db = connect_store(DB_PATH, DB_URL, json.dumps(CONFIG))
except Exception:
    st.error("Unable to connect to the café data store. Check the database configuration and try again.")
    st.stop()

def e(value): return html.escape(str(value), quote=True)
def raw(markup): st.markdown(markup, unsafe_allow_html=True)

raw("<style>" + floor.CSS + (ROOT / "assets" / "style.css").read_text() + "</style>")
raw(f"""
<div class="brandbar">
 <div class="wordmark"><img class="official-logo" src="{LOGO_URI}" alt="Rumah Kopi 38 logo"><div>{e(CAFE.upper())}<small>NOVA · DIGITAL CAFÉ</small></div></div>
 <div class="live"><i></i> CONNECTED</div>
</div>""")

if "cart" not in st.session_state: st.session_state.cart = {}
if "started_at" not in st.session_state: st.session_state.started_at = None
if "pending_id" not in st.session_state: st.session_state.pending_id = str(uuid.uuid4())
if "my_orders" not in st.session_state: st.session_state.my_orders = []
if "staff" not in st.session_state: st.session_state.staff = False
if "service_type" not in st.session_state: st.session_state.service_type = ""
if "booking_owner" not in st.session_state: st.session_state.booking_owner = str(uuid.uuid4())
HOLD_MINUTES = int(CONFIG.get("hold_minutes",10))

def go(nav):
    st.session_state.next_nav=nav
    st.rerun()

def my_hold(tables=None):
    tables=db.tables() if tables is None else tables
    return next((t for t in tables if t["status"]=="Reserved" and t.get("hold_owner")==st.session_state.booking_owner),None)

def service_label(o):
    return "TAKEAWAY · PICKUP" if o["service_type"]=="Takeaway" else f"DINE-IN · {o['table_id']}"

def choose_service(service):
    st.session_state.pending_table=None
    if service=="Takeaway": st.session_state.waiting6=False
    if service=="Takeaway" and st.session_state.service_type=="Dine-in":
        db.release(st.session_state.booking_owner)
    st.session_state.service_type=service
    st.session_state.customer_nav="Menu" if service=="Takeaway" else "Tables"

def start_page():
    hero()
    section("How would you like to order?")
    a,b=st.columns(2)
    with a, st.container(border=True):
        raw("""<div class="mode-card"><div class="mode-visual dining-scene"><div class="mini-table"><b></b><i></i><i></i><i></i><i></i></div></div><h3>Dine-in</h3><p>Find an available table, reserve it and enjoy your order here.</p></div>""")
        st.button("Select dine-in",type="primary",key="choose_dine",width="stretch",on_click=choose_service,args=("Dine-in",))
    with b,st.container(border=True):
        raw("""<div class="mode-card"><div class="mode-visual"><div class="bag-3d"><div></div><span>38</span></div></div><h3>Takeaway</h3><p>Order from the menu, pay at the counter and collect when ready.</p></div>""")
        st.button("Select takeaway",key="choose_takeaway",type="primary",width="stretch",on_click=choose_service,args=("Takeaway",))
    if DEMO: st.caption("Demo only · practice orders and estimated seating. No real payment is taken.")


def section(title, detail=""):
    raw(f'<div class="section-title"><h2>{e(title)}</h2><small>{e(detail)}</small></div>')

def hero():
    raw(f"""<div class="night38"><img alt="Illuminated Rumah Kopi 38 sign at dusk" src="{picture('sign.webp')}"><div class="nightCopy">
    <div class="hero-kicker"><span class="microdot"></span> CAFÉ & EATERY · PASIR GUDANG</div>
    <h1>Good coffee.<br><i>Better moments.</i></h1>
    <p>Choose dine-in or takeaway, then explore the menu at your own pace.</p></div></div>""")

def change_cart(item_id, delta):
    cart = dict(st.session_state.cart)
    old = cart.get(item_id, 0)
    amount = max(0, min(20, old + delta))
    if sum(cart.values()) - old + amount > 40: return
    if amount: cart[item_id] = amount
    else: cart.pop(item_id, None)
    st.session_state.cart = cart
    if delta > 0 and not st.session_state.started_at:
        st.session_state.started_at = now()

def book_selected_table(t):
    """Confirmation starts the hold; database rechecks the live status atomically."""
    try:
        st.session_state.pending_table=None
        db.book(t["id"],st.session_state.booking_owner,1,HOLD_MINUTES)
        st.session_state.service_type="Dine-in"
        go("Menu")
    except ValueError as exc:
        st.warning(f"{exc} The table status may have changed. Tap another available table.")
    except Exception:
        st.error("Could not book the table. Please try another available table.")

def table_grid(tables):
    # Native Streamlit buttons cover each table tile. The button remains keyboard
    # accessible, while its visual label and 3D illustration come from the tile.
    with st.container(key="table_board"):
        for zone in dict.fromkeys(t["zone"] for t in tables):
            raw(f'<div class="zone-title">{e(zone)}</div>')
            zone_tables=[t for t in tables if t["zone"]==zone]
            for start in range(0,len(zone_tables),4):
                cols=st.columns(4,gap="small")
                for col,t in zip(cols,zone_tables[start:start+4]):
                    with col,st.container(key=f"table_tile_{t['id']}"):
                        mine=t.get("hold_owner")==st.session_state.booking_owner and t["status"]=="Reserved"
                        picked=t["id"]==st.session_state.get("pending_table")
                        cls="mine" if mine or picked else t["status"].lower()
                        selectable=mine or t["status"]=="Available"
                        seats="".join(f'<i class="chair chair-{i}"></i>' for i in range(1,min(t["capacity"],6)+1))
                        scanned=st.query_params.get("table","")==t["id"]
                        status="✓ Selected" if picked else "Your booking" if mine else t["status"]
                        action="Untick" if picked else "Select" if mine else "Tap to tick" if selectable else "Not available"
                        raw(f"""<div class="t-card {e(cls)} {'bookable' if selectable else 'unbookable'}">
                            <div class="table-scene" aria-hidden="true"><div class="iso-table {e(cls)}"><b class="table-top"><span>{e(t['id'][1:])}</span></b>{seats}</div></div>
                            <div class="tn">{e(t['label'])}</div><div class="meta">{e(t['capacity'])} seats{' · QR table' if scanned else ''}</div>
                            <div class="table-indicator {e(cls)}"><span class="status-dot"></span>{e(status)}</div>
                            <div class="tile-action">{e(action)}{' →' if selectable else ''}</div></div>""")
                        label=f"{t['label']} · {status} · {t['capacity']} seats"
                        st.button(label,key=f"select_table_{t['id']}",disabled=not selectable,width="stretch",on_click=tick_table,args=(t['id'],))

def mapped_tables(tables):
    layout={t["id"]:t for t in CONFIG["tables"]}
    return [{**layout[t["id"]],**t} for t in tables if t["id"] in layout]

def tick_table(tid):
    st.session_state.pending_table=None if st.session_state.get("pending_table")==tid else tid

@st.fragment(run_every="2s")
def live_tables():
    seating,queue=db.seating()
    tables=mapped_tables(seating)
    hold=my_hold(tables)
    if service.waitlist(db,tables,hold,queue):return
    if hold:
        st.success(f"{hold['label']} held until {local_time(hold['hold_until'])[11:19]} MYT. Select another table and confirm to switch.")
        if st.button("Release my booking",key="release_booking",width="stretch"):
            st.session_state.pending_table=None
            db.release(st.session_state.booking_owner)
            st.rerun()
    elif not any(t["status"]=="Available" for t in tables):
        st.warning("All tables are currently unavailable. Wait here for updates or select takeaway.")
        st.button("Select takeaway",key="tables_takeaway",type="primary",on_click=choose_service,args=("Takeaway",))
    pending=st.session_state.get("pending_table")
    choice=next((t for t in tables if t["id"]==pending and (t["status"]=="Available" or t==hold)),None)
    if pending and not choice:
        st.session_state.pending_table=None
        st.session_state.lost_table=pending
    if choice:
        st.session_state.lost_table=None
    if st.session_state.get("lost_table"):
        st.warning(f"{st.session_state.lost_table} became unavailable. Please choose another table.")
    st.caption(f"Tap a green table to tick it. Tap again to clear · {HOLD_MINUTES} min hold after confirmation · Updated {datetime.now(MYT):%H:%M:%S} MYT")
    if st.session_state.get("seat_view","Floor plan")=="Floor plan":
        floor.draw(tables,st.session_state.booking_owner,st.query_params.get("table",""),tick_table,st.session_state.get("pending_table"))
    else:
        table_grid(tables)
    if choice:
        with st.container(key="confirm_seat"):
            seats=choice["capacity"]
            detail="Already held" if choice==hold else "Confirm to hold"
            st.markdown(f"**✓ {choice['id']} · {choice['zone']} · {seats} {'seat' if seats==1 else 'seats'}** · {detail}")
            if st.button("Confirm & open menu",key="confirm_"+choice["id"],type="primary",width="stretch"):
                if choice==hold:
                    st.session_state.pending_table=None
                    st.session_state.service_type="Dine-in"
                    go("Menu")
                book_selected_table(choice)
        raw('<div style="height:150px"></div>')
    st.caption("Updates every 2 seconds from bookings and staff changes. No occupancy sensors.")

@st.fragment(run_every="1s")
def hold_clock(tid,expiry):
    seconds=max(0,int((datetime.fromisoformat(expiry)-datetime.fromisoformat(now())).total_seconds()))
    if not seconds or seconds%5==0:
        current=my_hold()
        if not current or current["id"]!=tid or current["hold_until"]!=expiry:
            st.rerun()
    raw(f'<div class="timer38"><span>Dine-in · {e(tid)}</span><b>{seconds//60:02}:{seconds%60:02} left</b><span>{"Finish checkout soon" if seconds<=90 else "Table held"}</span></div>')

def sheet_data(idx):
    return picture(str(idx)+".webp")

def photo_art(index):
    sheet,k=divmod(index,12)
    cols,rows=(2,1) if sheet==6 else (4,3)
    x,y=k%cols,k//cols
    return f'<div class="plate6"><div style="background-image:var(--dish{sheet});background-size:{cols*100}% {rows*100}%;background-position:{100*x/(cols-1)}% {100*y/max(rows-1,1)}%"></div></div>'

def menu_page():
    if not st.session_state.service_type:
        start_page();return
    if st.session_state.service_type=="Dine-in":
        hold=my_hold()
        if not hold:
            st.warning("Tap an available table before choosing food and drinks.")
            live_tables();return
        hold_clock(hold["id"],hold["hold_until"])
    else:
        raw('<div class="journey"><span>TAKEAWAY</span><strong>Order for pickup</strong><small>Collect once ready</small></div>')
    section("Explore our menu")
    if st.session_state.cart:
        subtotal=sum(MENU_META[k]["price_cents"]*v for k,v in st.session_state.cart.items())
        if st.button(f"Review order   ·   {sum(st.session_state.cart.values())} items   ·   {money(subtotal)}",key="quickcart6",type="primary",width="stretch"):go("My order")
    menu = [dict(m, **{k:v for k,v in MENU_META[m["id"]].items() if k not in m}) for m in db.menu_items() if m["id"] in MENU_META]
    sections = list(dict.fromkeys(m["section"] for m in menu))
    # Put new dishes and specials prominently, retaining the original menu headings.
    for name in ("Menu Baru", "Kitchen Special"):
        if name in sections: sections.remove(name)
    sections = ["House Signatures", "Menu Baru", "Kitchen Special"] + [x for x in sections if x != "House Signatures"]
    a,b=st.columns([2,2])
    category = a.selectbox("Menu collection", sections+["All menu"], label_visibility="collapsed",key="menu_collection")
    search = b.text_input("Search menu",placeholder="Search all menu items",label_visibility="collapsed")
    q=search.casefold().strip()
    filtered=[m for m in menu if (q or category=="All menu" or m["section"]==category) and q in (m["name"]+" "+m["description"]+" "+m["section"]).casefold()]
    groups={}
    for m in filtered: groups.setdefault((m["section"],m["product"]),[]).append(m)
    products=list(groups.values())
    symbols={"Coffee":"☕","Non-coffee":"🍵","Food":"🍽️","Dessert":"🍰","Add-on":"＋"}
    unconfirmed=[m for m in CONFIG["unconfirmed"] if (q and q in (m["name"]+" "+m["section"]).casefold()) or (not q and (category==m["section"] or category=="All menu"))]
    if not products and not unconfirmed: st.info("No matching items.")
    page_count=max(1,(len(products)+11)//12)
    page=st.selectbox("Page",list(range(1,page_count+1)),key=f"catalog_page_{category}_{q}" ) if page_count>1 else 1
    if products: st.caption(f"{len(products)} menu selections" + (" across all collections" if q else ""))
    st.caption("AI illustrations · Serving size, toppings and selected variants may differ. See Menu book for the original café scans.")
    sheets=sorted({g[0]["photo"]//12 for g in products[(page-1)*12:page*12]})
    raw("<style>:root{"+"".join(f"--dish{i}:url({sheet_data(i)});" for i in sheets)+"}</style>")
    for start in range((page-1)*12,min(page*12,len(products)),3):
        columns=st.columns(3)
        for col,options in zip(columns,products[start:min(start+3,page*12)]):
            with col, st.container(border=True):
                first=options[0]
                raw(f"""<div class="menu-card">{photo_art(first["photo"])}
                  <div class="cat">{e(first['section'].upper())}</div><div class="name">{e(first['product'])}</div>
                  <div class="desc">{e(first['description'])}</div></div>""")
                if first.get("prep"):
                    raw(f'<div class="prep-time">⏱ Posted preparation time: {e(first["prep"])}</div>')
                bylabel={f"{m['variant']} · {money(m['price_cents'])}"+("" if m["available"] else " · Sold out"):m for m in options}
                if len(options)>1:
                    selected=st.selectbox("Choose option",list(bylabel),key=f"choose_{first['id']}")
                    m=bylabel[selected]
                else:
                    m=first
                    if m["variant"]: st.caption(m["variant"])
                raw(f'<div class="price">{money(m["price_cents"])}</div>')
                item_id=m["id"]
                qty=st.session_state.cart.get(item_id,0)
                st.button(f"{'Add to order' if not qty else f'Add another ({qty})'}  ＋" if m["available"] else "Sold out",
                          key=f"add_{item_id}", disabled=not bool(m["available"]) or qty>=20 or sum(st.session_state.cart.values())>=40,
                          on_click=change_cart,args=(item_id,1),width="stretch")
    if unconfirmed:
        with st.expander("Items to confirm with staff"):
            for m in unconfirmed:
                st.markdown(f"**{e(m['name'])}** — {e(m['description'])}")
            st.caption("These listings cannot be added to an order until the café confirms them.")
    def go_to_cart(): st.session_state.customer_nav = "My order"
    st.button("Review my order", type="primary", width="stretch", key="review_bottom",
              disabled=not st.session_state.cart, on_click=go_to_cart)

def menu_book():
    section("Menu book","RUMAH KOPI 38")
    if st.radio("Edition",["Photo edition","Original scans"],horizontal=True)=="Photo edition":
        items=CONFIG["menu"]
        group=st.selectbox("Collection",list(dict.fromkeys(i['section'] for i in items)))
        st.caption("AI illustrations · Portions and options may vary. Open Menu to place an order.")
        byname={}
        for item in items:
            if item["section"]==group:byname.setdefault(item["product"],[]).append(item)
        for idx in {g[0]["photo"]//12 for g in byname.values()}:
            raw("<style>:root{--dish"+str(idx)+":url("+sheet_data(idx)+");}</style>")
        tiles=[]
        for name,group_items in byname.items():
            prices="".join(f'<div class="row6"><span>{e(i["variant"] or "Original")}</span><b>{money(i["price_cents"])}</b></div>' for i in group_items)
            tiles.append(f'<article>{photo_art(group_items[0]["photo"])}<h4>{e(name)}</h4>{prices}</article>')
        raw('<div class="gallery6">'+"".join(tiles)+'</div>')
        return
    names=CONFIG["menu_pages"]
    choice=st.selectbox("Select menu page",list(range(1,16)),index=13,format_func=lambda i:f"{i:02} · {names[i-1]}")
    path=ROOT/"assets"/"menu"/(f"page-{choice:02}.jpg" if choice<15 else "new_board.webp")
    st.image(str(path),width=780,caption=names[choice-1])
    st.caption("Source scans supplied by the project team. Crossed-out items and unclear prices are not orderable. Staff should confirm price revisions and availability.")

def table_page():
    section("Find a table","LIVE TABLE MONITOR")
    st.radio("Seating view",["Floor plan","Table cards"],horizontal=True,key="seat_view",label_visibility="collapsed")
    live_tables()

def order_progress(o):
    if o["status"]=="Cancelled":
        st.error("This order was cancelled. Contact staff about any payment or seating.")
        return
    final="Picked up" if o["service_type"]=="Takeaway" else "Served"
    phases=["Checkout","Payment","Processing","Ready",final]
    pos={"Submitted":1 if not o["paid_at"] else 2,"Accepted":2,"Preparing":2,"Ready":3,"Served":4}[o["status"]]
    raw('<div class="order-flow">'+"".join(
        f'<div class="flow-stage {"done" if i<pos else "current" if i==pos else ""}">{e(stage)}</div>'
        for i,stage in enumerate(phases))+"</div>")

@st.fragment(run_every="2s")
def customer_orders():
    if not st.session_state.my_orders: return
    section("Track your orders","AUTO-REFRESHES")
    complete=st.session_state.setdefault('completed_v61',{})
    ids=st.session_state.my_orders[::-1]
    fresh={r['id']:r for r in db.order_batch([k for k in ids if k not in complete])}
    complete.update({k:r for k,r in fresh.items() if r['status'] in ('Served','Cancelled')})
    current=[fresh.get(k,complete.get(k)) for k in ids]
    service.alert('ready_ids',{o['id'] for o in current if o and o['status']=='Ready'},'Your order is ready')
    for o in current:
        if o:oid=o['id']
        if not o: continue
        with st.container(border=True):
            raw(f'<div class="order-title">Order #{e(o["id"][:8].upper())}</div><div class="order-table">{e(service_label(o))} · {e(local_time(o["submitted_at"]))} MYT</div>')
            order_progress(o)
            if o['status']!='Cancelled':
                st.progress({'Submitted':25 if o['paid_at'] else 10,'Accepted':40,'Preparing':65,'Ready':90,'Served':100}[o['status']],text=o['status'])
            if o['status']=='Served':service.feedback(db,oid)
            items=json.loads(o["items"])
            st.caption(" · ".join(f"{i['qty']}× {i['name']}" for i in items)+f"  |  {money(o['total_cents'])}")
            if o["status"]=="Cancelled": continue
            if not o["paid_at"]: st.warning("Awaiting counter payment. Show this order number to café staff.")
            elif o["status"]=="Submitted": st.success("Payment confirmed by staff. Waiting for acceptance.")
            elif o["status"] in ("Accepted","Preparing"): st.info("Payment confirmed. Your order is being processed.")
            elif o["status"]=="Ready":
                st.success("Ready for pickup! Please collect at the counter." if o["service_type"]=="Takeaway" else "Ready to serve! Staff will bring your order.")
            elif o["status"]=="Served":
                st.success("Order collected. Thank you!" if o["service_type"]=="Takeaway" else "Order served. Thank you for visiting!")
    st.caption("Keep this browser session open for order tracking.")

def cart_page():
    section("Your order")
    cart=st.session_state.cart
    if not cart:
        st.info("Your cart is empty. Add items from the menu.")
        if st.session_state.my_orders:customer_orders()
        return
    menu={m["id"]:m for m in db.menu_items()}
    total=0
    requests=[]
    for mid,qty in list(cart.items()):
        item=menu.get(mid)
        if not item: continue
        with st.container(border=True):
            a,b,c,d=st.columns([4,1,1,1.5])
            a.markdown(f"**{e(item['name'])}**")
            a.caption(f"{money(item['price_cents'])} each" + (" · Sold out" if not item['available'] else ""))
            b.button("−",key=f"minus_{mid}",on_click=change_cart,args=(mid,-1),width="stretch")
            c.button("+",key=f"plus_{mid}",on_click=change_cart,args=(mid,1),disabled=qty>=20 or not item["available"] or sum(cart.values())>=40,width="stretch")
            d.markdown(f"**× {qty}**")
            total+=qty*item["price_cents"]
            with st.expander("Customise · "+item["name"]):
                choices=["Less sweet","No added sugar","Less ice","No ice"] if item["category"] in ("Coffee","Non-coffee") else ["Sauce on side","No garnish"]
                request=st.selectbox("Request for all units",["Standard"]+choices,key="custom6_"+mid)
                if request!="Standard":requests.append(item["name"]+" - "+request)
                st.caption("Subject to staff confirmation. Confirm allergies at the counter.")
    st.metric("Order total",money(total))
    service=st.session_state.service_type
    if not service:
        st.warning("Select dine-in or takeaway first.")
        if st.button("Choose order type"): go("Start")
        return
    hold=my_hold() if service=="Dine-in" else None
    if service=="Dine-in" and not hold:
        st.warning("Your table booking expired or changed. Your cart is preserved. Book an available table again.")
        if st.button("Choose another table",type="primary"): go("Tables")
        return
    if hold: hold_clock(hold["id"],hold["hold_until"])
    table_id=hold["id"] if hold else None
    st.caption(f"{service} · {hold['label']}" if hold else "Takeaway · collect at the counter")
    note=st.text_area("Order note (optional)",placeholder="e.g. Less ice. Confirm allergies with staff.",max_chars=240)
    note=" | ".join(requests+([note] if note else []))
    if len(note)>240:st.warning("Shorten requests to 240 characters in total.")
    with st.container(border=True):
        st.markdown("### Payment")
        st.write("Pay at the café counter. Staff will confirm payment before processing your order.")
        st.caption("Prototype only: does not charge, collect bank or card details, or process refunds.")
    if st.button("Checkout & request payment",type="primary",width="stretch",key="checkout"):
        try:
            o=db.submit(table_id,dict(cart),note,st.session_state.started_at,st.session_state.pending_id,service,st.session_state.booking_owner)
            if o["id"] not in st.session_state.my_orders: st.session_state.my_orders.append(o["id"])
            st.session_state.cart={}
            st.session_state.started_at=None
            st.session_state.pending_id=str(uuid.uuid4())
            st.rerun()
        except ValueError as exc: st.error(str(exc))
        except Exception: st.error("Could not submit. Please retry; the order ID prevents duplicate retries.")
    if st.session_state.my_orders:customer_orders()

def customer_view():
    if "customer_nav" not in st.session_state: st.session_state.customer_nav="Start"
    if "next_nav" in st.session_state: st.session_state.customer_nav=st.session_state.pop("next_nav")
    qty=sum(st.session_state.cart.values())
    nav=st.radio("Customer navigation",["Start","Tables","Menu","Menu book","My order"],horizontal=True,width="stretch",key="customer_nav",
                 format_func=lambda val: f"My order ({qty})" if val=="My order" and qty else val,label_visibility="collapsed")
    with st.container(key="page38_"+nav.replace(" ","_")):
        route_customer(nav)

def route_customer(nav):
    if nav=="Start": start_page()
    elif nav=="Menu": menu_page()
    elif nav=="Menu book": menu_book()
    elif nav=="Tables": table_page()
    else: cart_page()

def staff_auth():
    if st.session_state.staff: return True
    section("Staff access")
    if not STAFF_PASSWORD:
        st.warning("Set a private STAFF_PASSWORD of at least 12 characters in Streamlit secrets before using Staff Console.")
        return False
    with st.form("staff_login"):
        pw=st.text_input("Staff password",type="password")
        if st.form_submit_button("Sign in",type="primary"):
            if secrets.compare_digest(pw.encode(), STAFF_PASSWORD.encode()):
                st.session_state.staff=True
                st.rerun()
            else: st.error("Incorrect password.")
    if DEMO: st.caption("Prototype access only. Use a private password before sharing the URL.")
    return False

@st.fragment(run_every="2s")
def staff_orders():
    if not st.session_state.staff: return
    active,served_today=db.staff_snapshot()
    service.alert("staff_ids",{o["id"] for o in active},"New customer order")
    a,b,c=st.columns(3)
    a.metric("Awaiting payment",sum(o["status"]=="Submitted" and not o["paid_at"] for o in active))
    b.metric("In preparation",sum(o["status"] in ("Accepted","Preparing") for o in active))
    c.metric("Served today",served_today)
    raw(f'<div class="sync"><span>Orders refresh every 2 seconds</span><span>{datetime.now(MYT):%H:%M:%S} MYT</span></div>')
    if not active: st.info("No active orders. New customer orders will appear here.")
    for o in sorted(active,key=lambda o:(o["submitted_at"],o["id"])):
        oid=o["id"]
        with st.container(border=True):
            a,b=st.columns([3,1])
            a.markdown(f"### #{e(oid[:8].upper())} · {e(service_label(o))}")
            b.markdown(f"**{e(o['status'])}**")
            if o["accepted_at"] and not o["ready_at"]:st.caption(f"Kitchen timer · {minutes(o['accepted_at'],now()):.1f} min")
            b.caption("Paid" if o["paid_at"] else "Awaiting payment")
            for item in json.loads(o["items"]):
                st.write(f"{item['qty']} × {item['name']}")
            if o["note"]: st.text("Customer note: "+o["note"])
            st.caption(f"{money(o['total_cents'])} · Submitted {local_time(o['submitted_at'])}")
            if not o["paid_at"] and o["status"]=="Submitted":
                st.caption("Confirm only after verifying payment at the counter.")
                if st.button("Confirm counter payment",key="pay_"+oid,type="primary",width="stretch"):
                    try: db.confirm_payment(oid)
                    except ValueError as exc: st.error(str(exc));return
                    st.rerun()
            options=NEXT_STATE[o["status"]]
            b1,b2,b3=st.columns([2,1,2])
            advance_to=next((x for x in options if x!="Cancelled"),None)
            if advance_to=="Ready" and len({service.station_for(i) for i in json.loads(o["items"])})>1:
                advance_to=None
                b1.caption("Complete both stations in Kitchen.")
            if advance_to and b1.button(("Collected" if o["service_type"]=="Takeaway" and advance_to=="Served" else advance_to), key="next_"+oid,type="primary",width="stretch",disabled=(advance_to=="Accepted" and not o["paid_at"])):
                try: db.advance(oid,advance_to)
                except ValueError as exc: st.error(str(exc)); return
                st.rerun()
            if "Cancelled" in options:
                # Two-step cancellation prevents accidental cancellation.
                if b2.button("Cancel",key="cancel_"+oid,width="stretch"):
                    st.session_state["confirm_"+oid]=True
                if st.session_state.get("confirm_"+oid):
                    if o["paid_at"]: b2.caption("Paid order: handle refund manually if applicable.")
                    if b2.button("Confirm cancel",key="confirm_cancel_"+oid,width="stretch"):
                        try: db.advance(oid,"Cancelled")
                        except ValueError as exc: st.error(str(exc)); return
                        st.session_state.pop("confirm_"+oid,None)
                        st.rerun()
            has_drink=any(i["category"] in ("Coffee","Non-coffee") for i in json.loads(o["items"]))
            if has_drink and o["accepted_at"] and not o["first_drink_at"]:
                if b3.button("First drink served",key="drink_"+oid,width="stretch"):
                    try: db.first_drink(oid)
                    except ValueError as exc: st.error(str(exc)); return
                    st.rerun()
            elif o["first_drink_at"]: b3.caption("First drink timing saved.")

@st.fragment(run_every="2s")
def staff_tables():
    section("Manage seating","STAFF ONLY")
    seating,queue=db.seating()
    st.caption(f"{len(queue)} parties waiting · Updates every 2 seconds")
    for i,t in enumerate(queue,1):
        st.write(f"{i}. {t['owner'][:6].upper()} · {t['size']} guests · {minutes(t['joined'],now()):.1f} min")
        if st.button("Remove absent party",key="dismiss"+t['owner']):
            with db.conn(True) as con:db.execute(con,"DELETE FROM nova_queue WHERE owner=?",(t['owner'],))
            st.rerun()
    st.caption("Change status when the party leaves or table is cleaned. Checkout converts a held table to occupied. A manual status change overrides any active customer hold.")
    tables=mapped_tables(seating)
    floor.draw(tables)
    for t in tables:
        with st.container(border=True):
            a,b,c=st.columns([2,2,1])
            a.markdown(f"**{e(t['label'])}**")
            a.caption(f"{t['zone']} · {t['capacity']} seats")
            if t.get("hold_until"): a.caption(f"Customer hold until {local_time(t['hold_until'])[11:16]} MYT")
            # Buttons use current persisted value, not automatic booking.
            state=b.selectbox(f"Status {t['id']}",TABLE_STATES,index=TABLE_STATES.index(t["status"]),key=f"status_{t['id']}_{t['updated_at']}",label_visibility="collapsed")
            if c.button("Save",key=f"table_save_{t['id']}",width="stretch"):
                db.set_table(t["id"],state)
                st.rerun()
    if st.button("Refresh table statuses"): st.rerun()

def staff_menu():
    section("Menu availability")
    st.caption("Switch items between available and sold out. Edit cafe.json for approved names, prices and categories.")
    menu=db.menu_items()
    collections=list(dict.fromkeys(MENU_META[m["id"]]["section"] for m in menu if m["id"] in MENU_META))
    choice=st.selectbox("Menu collection",collections+["All menu"])
    for m in menu:
        if m["id"] not in MENU_META or (choice!="All menu" and MENU_META[m["id"]]["section"]!=choice): continue
        with st.container(border=True):
            a,b,c=st.columns([3,1,1])
            a.markdown(f"**{e(m['name'])}** · {money(m['price_cents'])}")
            b.write("Available" if m["available"] else "Sold out")
            if c.button("Mark sold out" if m["available"] else "Enable",key=f"menu_toggle_{m['id']}",width="stretch"):
                db.set_menu_availability(m["id"],not m["available"])
                st.rerun()

def csv_bytes(rows, columns):
    import pandas as pd
    return pd.DataFrame(rows,columns=columns).to_csv(index=False).encode("utf-8-sig")

def analytics():
    section("ICC monitoring & validation")
    st.caption("Actual recorded orders only. Do not treat prototype test orders as research participants.")
    import pandas as pd, icc
    icc.view()
    period=st.date_input("Submission date",value=datetime.now(MYT).date())
    if not period:return
    subset=db.daily_orders(period)
    accepted=[minutes(o["submitted_at"],o["accepted_at"]) for o in subset if o["accepted_at"]]
    drinks=[minutes(o["accepted_at"],o["first_drink_at"]) for o in subset if o["first_drink_at"] and o["accepted_at"]]
    md=lambda xs: f"{pd.Series(xs).median():.2f} min" if xs else "—"
    a,b,c=st.columns(3)
    a.metric("Submitted QR orders",len(subset))
    b.metric("Median submit → accept",md(accepted),help=f"Recorded n={len(accepted)}")
    c.metric("Median accept → first drink",md(drinks),help=f"Recorded n={len(drinks)}")
    if subset:
        count=pd.Series([o["status"] for o in subset]).value_counts().reindex(ORDER_STATES,fill_value=0)
        st.bar_chart(count.rename("Orders"),color="#D7A76B")
        st.dataframe(pd.DataFrame([{"Order":o["id"][:8].upper(),"Service":o["service_type"],"Table":o["table_id"],"Payment confirmed":local_time(o["paid_at"]),"Status":o["status"],"Submitted":local_time(o["submitted_at"]),"Accepted":local_time(o["accepted_at"]),"First drink":local_time(o["first_drink_at"]),"Total (RM)":o["total_cents"]/100} for o in subset]),width="stretch",hide_index=True)
    else: st.info("No orders recorded for this date.")
    columns=["Order ID","Channel","Service type","Table","Payment confirmed (MYT)","Order started (MYT)","QR submitted (MYT)","Accepted by staff (MYT)","First drink served (MYT)","All served (MYT)","Status","Start to acceptance (min)","Submission to acceptance (min)","Acceptance to first drink (min)"]
    report=[[
        o["id"],o["channel"],o["service_type"],o["table_id"],local_time(o["paid_at"]),local_time(o["started_at"]),local_time(o["submitted_at"]),local_time(o["accepted_at"]),
        local_time(o["first_drink_at"]),local_time(o["served_at"]),o["status"],minutes(o["started_at"],o["accepted_at"]),
        minutes(o["submitted_at"],o["accepted_at"]),minutes(o["accepted_at"],o["first_drink_at"])
    ] for o in subset]
    st.download_button("Export QR timing CSV",csv_bytes(report,columns),file_name=f"NOVA_QR_Timings_{period}.csv",mime="text/csv",type="primary")
    st.info("For the ICC field sheet, observers must still record arrival time, walkaways, counter orders and observation-window counts. 'Order started' here means the first item added to the cart, not arrival.")

def qr_url(base,table_id):
    p=urlsplit(base)
    if p.scheme not in ("http","https") or not p.netloc: return ""
    query=dict(parse_qsl(p.query,keep_blank_values=True)); query.pop("view",None); query.pop("table",None)
    if table_id: query["table"]=table_id
    return urlunsplit((p.scheme,p.netloc,p.path,urlencode(query),""))

def qr_studio():
    section("Table QR Studio")
    st.caption("Enter the actual deployed Streamlit URL or LAN address. General QR opens the service selection. A table QR highlights the table. Tap it and confirm to reserve it.")
    base=st.text_input("Customer app URL",value=APP_URL,placeholder="https://your-app.streamlit.app")
    if not base: st.info("Deploy or launch the app first, then enter its reachable URL."); return
    tables=[{"id":"","label":"General customer QR"}]+db.tables()
    labels={t["label"]:t["id"] for t in tables}
    selected=st.selectbox("QR location",list(labels),key="qr_table")
    url=qr_url(base,labels[selected])
    if not url: st.error("Enter a valid http:// or https:// URL");return
    if urlsplit(url).hostname in ("localhost","127.0.0.1"): st.warning("A customer's phone cannot reach a QR linking to localhost. Use your computer's Wi-Fi/LAN IP or deployed HTTPS URL.")
    qr=qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M,box_size=10,border=4)
    qr.add_data(url);qr.make(fit=True)
    buf=io.BytesIO();qr.make_image(fill_color="#281a12",back_color="white").save(buf,format="PNG")
    st.image(buf.getvalue(),caption=f"{CAFE} · {selected}",width=260)
    st.code(url,language=None)
    st.download_button("Download table QR PNG",buf.getvalue(),f"NOVA_{labels[selected] or 'GENERAL'}_QR.png","image/png")

def owner_view():
    if not st.session_state.staff:return
    section("Owner analytics","RUMAH KOPI 38 · MYT")
    password=str(setting("OWNER_PASSWORD",""))
    if password and not st.session_state.get("owner_allowed"):
        if len(password.strip())<12 or password.startswith("CHANGE_ME"):
            st.warning("Configure a private OWNER_PASSWORD of at least 12 characters.")
            return
        with st.form("owner_login",clear_on_submit=True):
            attempt=st.text_input("Owner password",type="password")
            if st.form_submit_button("Unlock analytics"):
                if secrets.compare_digest(password.encode(),attempt.encode()):
                    st.session_state.owner_allowed=True
                    st.rerun()
                else:st.error("Incorrect owner password.")
        return
    a,b,c=st.columns([3,2,1])
    mode=a.radio("Period",["Day","Week","Month"],horizontal=True,key="period38")
    d=b.date_input("Date within period",datetime.now(MYT).date(),key="owner_day")
    c.button("Refresh",key="refresh38",width="stretch")
    if not d:return
    import insights
    start,end=insights.period(d,mode)
    rows=db.period_orders(start,end)
    snap=insights.summarize(rows,d,mode)
    st.caption(("DEMO  ·  " if DEMO else "")+snap["dates"]+"   /   Updated "+snap["stamp"])
    if not rows:st.info("No orders were submitted in this period.")
    raw(insights.dashboard(snap))
    prev_start,prev_end=insights.period(start-timedelta(days=1),mode)
    previous=insights.summarize(db.period_orders(prev_start,prev_end),prev_start,mode)
    reviews=db.reviews(start,end)
    snap['extra']=service.extra(rows,reviews,previous,snap)
    snap['previous']=previous['dates']
    st.subheader("Performance & feedback")
    st.caption("Previous full period · "+previous['dates']+" · Feedback grouped by response date. Missing values appear as —.")
    for i in range(0,9,3):
        for col,(k,v) in zip(st.columns(3),snap['extra'][i:i+3]):col.metric(k,v,border=True)
    with st.expander("Customer comments"):
        for r in reviews:
            if r['comment']:st.text(f"{local_time(r['recorded'])} · {r['rating']}/5 · {r['comment']}")
        if not any(r['comment'] for r in reviews):st.caption("No comments received.")
    st.caption("Grouped by submission time in Malaysia. Paid sales include staff-confirmed, non-cancelled orders. Median to accept runs from submission to staff acceptance. Refunds are not tracked.")
    st.download_button("Download "+mode.lower()+" report · PDF",insights.report(snap,DEMO),
                       file_name=f"RK38_{mode}_{start}.pdf",mime="application/pdf",type="primary",on_click="ignore")
    if password and st.button("Lock analytics"):
        st.session_state.owner_allowed=False
        st.rerun()

def staff_view():
    if not staff_auth(): return
    a,b=st.columns([5,1])
    a.markdown("## Staff console")
    if b.button("Sign out",width="stretch"):
        st.session_state.owner_allowed=False; st.session_state.staff=False; st.rerun()
    panel=st.radio("Staff navigation",["Live orders","Kitchen","Tables","Menu control","Owner analytics","ICC analytics","QR studio"],horizontal=True,width="stretch",key="staff_nav",label_visibility="collapsed")
    if panel!="Owner analytics": st.session_state.owner_allowed=False
    if panel=="Owner analytics": owner_view()
    elif panel=="Kitchen": service.kitchen(db)
    elif panel=="Live orders": staff_orders()
    elif panel=="Tables": staff_tables()
    elif panel=="Menu control": staff_menu()
    elif panel=="ICC analytics": analytics()
    else: qr_studio()

with st.sidebar:
    st.markdown("### NOVA QR")
    mode=st.radio("Access",["Customer","Staff console"],index=1 if st.query_params.get("view")=="staff" else 0)
    if st.toggle("Sound alerts",key="notify6",help="Keep the relevant page open. Your browser may require audio permission."):
        if st.button("Test sound"):st.audio(service.tone(),format="audio/wav",autoplay=True)
    st.caption("Rumah Kopi 38 · QR self-ordering pilot")
    if DEMO: st.caption("Prototype mode: estimated seating; supplied café menu")
    if not DB_URL: st.caption("Temporary SQLite demo · cloud restarts may erase orders")
    else: st.caption("Shared PostgreSQL storage")
if mode=="Customer":
    st.session_state.owner_allowed=False
    customer_view()
else: staff_view()
raw(f'<div class="footer">{e(CAFE)} · {e(CONFIG["address"])}<br>{e(CONFIG["opening_hours"])}<br>Group NOVA · ICC QR ordering prototype</div>')
