"""Database contract for NOVA QR café. SQLite locally or PostgreSQL for durable cloud use."""
from __future__ import annotations
import json, sqlite3, uuid, time, threading
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

MYT = ZoneInfo("Asia/Kuala_Lumpur")
TABLE_STATES = ("Available", "Occupied", "Cleaning", "Reserved")
ORDER_STATES = ("Submitted", "Accepted", "Preparing", "Ready", "Served", "Cancelled")
NEXT_STATE = {"Submitted": ("Accepted", "Cancelled"), "Accepted": ("Preparing", "Cancelled"),
              "Preparing": ("Ready", "Cancelled"), "Ready": ("Served", "Cancelled"),
              "Served": (), "Cancelled": ()}
TIMESTAMP_COL = {"Accepted": "accepted_at", "Preparing": "preparing_at",
                 "Ready": "ready_at", "Served": "served_at", "Cancelled": "cancelled_at"}

def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")

def local_time(iso):
    if not iso: return ""
    return datetime.fromisoformat(iso).astimezone(MYT).strftime("%Y-%m-%d %H:%M:%S")

def minutes(a,b):
    if not a or not b: return None
    return round((datetime.fromisoformat(b)-datetime.fromisoformat(a)).total_seconds()/60,2)

def money(cents):
    return f"RM {cents / 100:.2f}"

class Store:
    def __init__(self, path, database_url=""):
        self.path = str(path)
        self.database_url = database_url or ""
        self.pg = bool(self.database_url)
        self._reads={}
        self._guard=threading.RLock()
        self._revision=0
        self._locks={key:threading.Lock() for key in ('seats','menu','staff','kitchen')}
        if self.pg:
            from psycopg.rows import dict_row
            from psycopg_pool import ConnectionPool
            self.pool = ConnectionPool(
                self.database_url, min_size=0, max_size=4, timeout=12,
                max_idle=60, check=ConnectionPool.check_connection,
                kwargs={"autocommit": True, "row_factory": dict_row, "connect_timeout": 8, "prepare_threshold": None},
                open=True)


    def _recent(self,key,load,ttl=.45):
        # Share only identical server-side reads across simultaneous viewers.
        # Writes always recheck authoritative rows inside a transaction.
        if not self.pg:return load()
        with self._locks[key]:
            with self._guard:
                rev=self._revision
                old=self._reads.get(key)
                if old and time.monotonic()<old[0]:return old[1]
            value=load()
            with self._guard:
                if rev==self._revision:self._reads[key]=(time.monotonic()+ttl,value)
            return value

    @contextmanager
    def conn(self,write=False):
        with self._connection(write) as db:
            yield db
        if write:
            with self._guard:
                self._revision+=1
                self._reads.clear()

    @contextmanager
    def _connection(self, write=False):
        if self.pg:
            with self.pool.connection() as db:
                if write:
                    with db.transaction():
                        yield db
                else:
                    yield db
            return
        else:
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(self.path, timeout=10)
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA busy_timeout=10000")
            db.execute("PRAGMA foreign_keys=ON")
            if write: db.execute("BEGIN IMMEDIATE")
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def execute(self, db, sql, args=()):
        return db.execute(sql.replace("?", "%s") if self.pg else sql, args)

    def rows(self, db, sql, args=()):
        return [dict(r) for r in self.execute(db, sql, args).fetchall()]

    def init(self, config):
        self.hold_minutes=int(config.get("hold_minutes",10))
        self.active_menu_ids = {m["id"] for m in config["menu"]}
        with self.conn(True) as db:
            for sql in [
                """CREATE TABLE IF NOT EXISTS cafe_tables (
                    id TEXT PRIMARY KEY, label TEXT NOT NULL, capacity INTEGER NOT NULL,
                    zone TEXT NOT NULL, status TEXT NOT NULL, updated_at TEXT NOT NULL,
                    hold_owner TEXT, hold_until TEXT)""",
                """CREATE TABLE IF NOT EXISTS menu (
                    id TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT NOT NULL,
                    description TEXT NOT NULL, price_cents INTEGER NOT NULL,
                    available INTEGER NOT NULL DEFAULT 1)""",
                """CREATE TABLE IF NOT EXISTS orders (
                    id TEXT PRIMARY KEY, table_id TEXT REFERENCES cafe_tables(id),
                    items TEXT NOT NULL, total_cents INTEGER NOT NULL, note TEXT NOT NULL,
                    status TEXT NOT NULL, channel TEXT NOT NULL,
                    started_at TEXT, submitted_at TEXT NOT NULL, accepted_at TEXT,
                    preparing_at TEXT, ready_at TEXT, served_at TEXT, cancelled_at TEXT,
                    first_drink_at TEXT, updated_at TEXT NOT NULL,
                    service_type TEXT NOT NULL, payment_method TEXT NOT NULL, paid_at TEXT)""",
                "CREATE TABLE IF NOT EXISTS nova_queue(owner TEXT PRIMARY KEY,size INTEGER NOT NULL,joined TEXT NOT NULL,expires TEXT NOT NULL)",
                "CREATE TABLE IF NOT EXISTS nova_feedback(order_id TEXT PRIMARY KEY REFERENCES orders(id),rating INTEGER,ease INTEGER,speed INTEGER,comment TEXT,recorded TEXT)",
                "CREATE TABLE IF NOT EXISTS nova_stations(order_id TEXT REFERENCES orders(id),station TEXT,completed TEXT,PRIMARY KEY(order_id,station))",
                "CREATE INDEX IF NOT EXISTS orders_live_idx ON orders(submitted_at,id) WHERE status NOT IN ('Served','Cancelled')",
                "CREATE INDEX IF NOT EXISTS orders_time_idx ON orders(submitted_at)",
                "CREATE INDEX IF NOT EXISTS orders_status_idx ON orders(status, submitted_at)",
                "CREATE UNIQUE INDEX IF NOT EXISTS table_hold_owner_idx ON cafe_tables(hold_owner) WHERE hold_owner IS NOT NULL"
            ]: self.execute(db, sql)
            # One multi-row upsert per catalog. Preserve live state and skip unchanged rows.
            def upsert(prefix,rows,columns,table):
                groups=','.join('('+','.join('?' for _ in r)+')' for r in rows)
                if not groups:return
                changes=','.join(f'{k}=excluded.{k}' for k in columns)
                diff=' OR '.join(f'{table}.{k}<>excluded.{k}' for k in columns)
                self.execute(db,f"{prefix} VALUES {groups} ON CONFLICT(id) DO UPDATE SET {changes} WHERE {diff}",
                             tuple(v for row in rows for v in row))
            upsert('INSERT INTO cafe_tables(id,label,capacity,zone,status,updated_at)',
                [(t['id'],t['label'],t['capacity'],t['zone'],'Available',now()) for t in config['tables']],
                ('label','capacity','zone'),'cafe_tables')
            upsert('INSERT INTO menu(id,name,category,description,price_cents,available)',
                [(m['id'],m['name'],m['category'],m['description'],m['price_cents'],1) for m in config['menu']],
                ('name','category','description','price_cents'),'menu')

    def _expire_holds(self, db):
        ts=now()
        self.execute(db,"UPDATE cafe_tables SET status='Available', hold_owner=NULL, hold_until=NULL, updated_at=? WHERE status='Reserved' AND hold_owner IS NOT NULL AND hold_until<=?",(ts,ts))

    def _snapshot(self,db):
        # One statement also keeps waitlist and occupancy consistent.
        data=self.rows(db,"""SELECT id,label,capacity,zone,status,updated_at,hold_owner,hold_until FROM cafe_tables
                 UNION ALL SELECT owner,NULL,size,NULL,NULL,joined,NULL,expires FROM nova_queue""")
        tables=sorted((r for r in data if r['status'] is not None),key=lambda r:r['id'])
        queue=sorted((dict(owner=r['id'],size=r['capacity'],joined=r['updated_at'],expires=r['hold_until'])
                      for r in data if r['status'] is None),key=lambda r:(r['joined'],r['owner']))
        return tables,queue

    def _read_seating(self):
        with self.conn() as db:
            tables,queue=self._snapshot(db)
        ts=now()
        free=max((r['capacity'] for r in tables if r['status']=='Available'),default=0)
        if (any(r['hold_owner'] and r['hold_until']<=ts for r in tables)
            or any(r['expires']<=ts or r['size']<=free for r in queue)):
            with self.conn(True) as db:
                self._expire_holds(db)
                self.allocate(db)
                return self._snapshot(db)
        return tables,queue

    def seating(self):
        return self._recent('seats',self._read_seating)

    def tables(self):
        return self.seating()[0]

    def order_batch(self,ids):
        if not ids:return []
        by_id={}
        with self.conn() as db:
            for i in range(0,len(ids),400):
                chunk=ids[i:i+400]
                marks=','.join('?' for k in chunk)
                by_id.update((r['id'],r) for r in self.rows(db,f'SELECT * FROM orders WHERE id IN ({marks})',chunk))
        return [by_id[k] for k in ids if k in by_id]

    def staff_snapshot(self):
        def load():
            midnight=datetime.now(MYT).replace(hour=0,minute=0,second=0,microsecond=0)
            bounds=tuple(d.astimezone(timezone.utc).isoformat(timespec='seconds') for d in (midnight,midnight+timedelta(days=1)))
            with self.conn() as db:
                rows=self.rows(db,"""WITH summary AS (
                    SELECT count(*) AS served_count FROM orders WHERE status='Served' AND submitted_at>=? AND submitted_at<?)
                    SELECT a.*,summary.served_count FROM summary LEFT JOIN orders a
                    ON a.status NOT IN ('Served','Cancelled')""",bounds)
            return [r for r in rows if r['id']],rows[0]['served_count']
        return self._recent('staff',load)

    def kitchen_snapshot(self):
        def load():
            with self.conn() as db:
                rows=self.rows(db,"""SELECT o.id,o.table_id,o.items,o.note,o.status,o.accepted_at,s.station
                    FROM orders o LEFT JOIN nova_stations s ON o.id=s.order_id
                    WHERE o.status IN ('Accepted','Preparing') ORDER BY o.submitted_at,o.id""")
            return list({r['id']:r for r in rows}.values()),{(r['id'],r['station']) for r in rows if r['station']}
        return self._recent('kitchen',load)

    def daily_orders(self,d):
        bounds=tuple(datetime(day.year,day.month,day.day,tzinfo=MYT).astimezone(timezone.utc).isoformat(timespec="seconds") for day in (d,d+timedelta(days=1)))
        with self.conn() as db:
            return self.rows(db,"SELECT * FROM orders WHERE submitted_at>=? AND submitted_at<? ORDER BY submitted_at DESC,id DESC",bounds)

    def book(self, table_id, owner, party_size=1, hold_minutes=10):
        try: uuid.UUID(owner)
        except (ValueError,TypeError,AttributeError): raise ValueError("Invalid booking session.")
        if type(party_size) is not int or party_size<1 or not 1<=hold_minutes<=30: raise ValueError("Invalid booking size or duration.")
        with self.conn(True) as db:
            self._expire_holds(db)
            self.allocate(db)
            if self.rows(db,"SELECT owner FROM nova_queue WHERE owner=?",(owner,)):raise ValueError("Leave the queue to select another table.")
            # Rollback also preserves any old hold if the requested table is unavailable.
            self.execute(db,"UPDATE cafe_tables SET status='Available', hold_owner=NULL,hold_until=NULL,updated_at=? WHERE hold_owner=? AND id<>?",(now(),owner,table_id))
            ts=now()
            expiry=(datetime.now(timezone.utc)+timedelta(minutes=hold_minutes)).isoformat(timespec="seconds")
            r=self.execute(db,"UPDATE cafe_tables SET status='Reserved', hold_owner=?, hold_until=?,updated_at=? WHERE id=? AND capacity>=? AND (status='Available' OR (status='Reserved' AND hold_owner=?))",(owner,expiry,ts,table_id,party_size,owner))
            if r.rowcount!=1: raise ValueError("This table is unavailable or too small. Choose another table.")
            return self.rows(db,"SELECT * FROM cafe_tables WHERE id=?",(table_id,))[0]

    def release(self, owner):
        with self.conn(True) as db:
            self.execute(db,"DELETE FROM nova_queue WHERE owner=?",(owner,))
            self.execute(db,"UPDATE cafe_tables SET status='Available',hold_owner=NULL,hold_until=NULL,updated_at=? WHERE status='Reserved' AND hold_owner=?",(now(),owner))


    def menu_items(self):
        return self._recent('menu',self._menu,ttl=1.5)

    def _menu(self):
        with self.conn() as db:
            rows = self.rows(db, "SELECT * FROM menu ORDER BY id")
            return [m for m in rows if m["id"] in self.active_menu_ids] if hasattr(self,"active_menu_ids") else rows

    def set_table(self, table_id, state):
        if state not in TABLE_STATES: raise ValueError("Invalid table status.")
        with self.conn(True) as db:
            r=self.execute(db,"UPDATE cafe_tables SET status=?, updated_at=?, hold_owner=NULL, hold_until=NULL WHERE id=?",(state,now(),table_id))
            if r.rowcount != 1: raise ValueError("Table not found.")

    def set_menu_availability(self, item_id, available):
        with self.conn(True) as db:
            r=self.execute(db,"UPDATE menu SET available=? WHERE id=?",(int(bool(available)),item_id))
            if r.rowcount != 1: raise ValueError("Menu item not found.")

    def submit(self, table_id, cart, note, started_at, order_id, service_type="Dine-in", owner=None, payment_method="Pay at counter"):
        if service_type not in ("Dine-in","Takeaway"): raise ValueError("Select a valid order type.")
        if payment_method!="Pay at counter": raise ValueError("Unsupported payment option.")
        if service_type=="Takeaway": table_id=None
        if not cart: raise ValueError("Your cart is empty.")
        if len(str(note)) > 240: raise ValueError("Notes must be 240 characters or fewer.")
        if not isinstance(cart,dict) or len(cart)>40: raise ValueError("Invalid cart.")
        if any(type(q) is not int or not 1 <= q <= 20 for q in cart.values()):
            raise ValueError("Each item quantity must be between 1 and 20.")
        if sum(cart.values())>40: raise ValueError("Maximum 40 items per order.")
        try: uuid.UUID(order_id)
        except ValueError: raise ValueError("Invalid order reference.")
        with self.conn(True) as db:
            # Idempotent retry using same UUID within a customer session.
            existing=self.rows(db,"SELECT * FROM orders WHERE id=?",(order_id,))
            if existing: return existing[0]
            self._expire_holds(db)
            if service_type=="Dine-in":
                ts=self.rows(db,"SELECT * FROM cafe_tables WHERE id=?"+(" FOR UPDATE" if self.pg else ""),(table_id,))
                if not ts: raise ValueError("Book a valid table first.")
                t=ts[0]
                if not owner or t["status"]!="Reserved" or t["hold_owner"]!=owner or not t["hold_until"] or t["hold_until"]<=now():
                    raise ValueError("Your booking is unavailable or expired. Return to Tables and book again.")
            marks=','.join('?' for _ in cart)
            menu={m["id"]:m for m in self.rows(db,f"SELECT * FROM menu WHERE id IN ({marks})",tuple(cart))}
            items=[]
            for item_id, qty in cart.items():
                m=menu.get(item_id)
                if not m or not m["available"] or (hasattr(self,"active_menu_ids") and item_id not in self.active_menu_ids): raise ValueError("An item is no longer available. Update your cart.")
                items.append({"id":item_id,"name":m["name"],"category":m["category"],"qty":qty,"price_cents":m["price_cents"]})
            total=sum(i["price_cents"]*i["qty"] for i in items)
            timestamp=now()
            self.execute(db, """INSERT INTO orders(id,table_id,items,total_cents,note,status,channel,started_at,submitted_at,updated_at,service_type,payment_method)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO NOTHING""",
                (order_id,table_id,json.dumps(items,ensure_ascii=False),total,str(note).strip(),"Submitted","QR",started_at,timestamp,timestamp,service_type,payment_method))
            if service_type=="Dine-in":
                self.execute(db,"UPDATE cafe_tables SET status='Occupied',hold_owner=NULL,hold_until=NULL,updated_at=? WHERE id=? AND hold_owner=?",(timestamp,table_id,owner))
            return self.rows(db,"SELECT * FROM orders WHERE id=?",(order_id,))[0]

    def confirm_payment(self, order_id):
        with self.conn(True) as db:
            rows=self.rows(db,"SELECT * FROM orders WHERE id=?"+(" FOR UPDATE" if self.pg else ""),(order_id,))
            if not rows: raise ValueError("Order not found.")
            o=rows[0]
            if o["paid_at"]: return
            if o["status"]!="Submitted": raise ValueError("Only an open submitted order can be paid.")
            ts=now()
            self.execute(db,"UPDATE orders SET paid_at=?,updated_at=? WHERE id=?",(ts,ts,order_id))

    def get_order(self, order_id):
        with self.conn() as db:
            rows=self.rows(db,"SELECT * FROM orders WHERE id=?",(order_id,))
            return rows[0] if rows else None

    def period_orders(self,start,end):
        bounds=tuple(datetime(d.year,d.month,d.day,tzinfo=MYT).astimezone(timezone.utc).isoformat(timespec="seconds") for d in (start,end))
        with self.conn() as db:
            return self.rows(db,"SELECT items,status,submitted_at,paid_at,accepted_at,ready_at,preparing_at,total_cents,service_type FROM orders WHERE submitted_at>=? AND submitted_at<?",bounds)

    def orders(self, active_only=False):
        with self.conn() as db:
            where=" WHERE status NOT IN ('Served','Cancelled')" if active_only else ""
            return self.rows(db,"SELECT * FROM orders"+where+" ORDER BY submitted_at DESC, id DESC")

    def advance(self, order_id, state):
        if state not in ORDER_STATES: raise ValueError("Invalid order status.")
        with self.conn(True) as db:
            rows=self.rows(db,"SELECT * FROM orders WHERE id=?" + (" FOR UPDATE" if self.pg else ""),(order_id,))
            if not rows: raise ValueError("Order not found.")
            order=rows[0]
            if state == order["status"]: return
            if state not in NEXT_STATE[order["status"]]:
                raise ValueError("Order status changed. Refresh and choose a valid action.")
            if state=="Ready" and len({station_for(i) for i in json.loads(order["items"])})>1:
                raise ValueError("Complete both stations in Kitchen.")
            if state=="Accepted" and not order["paid_at"]:
                raise ValueError("Confirm counter payment before accepting the order.")
            ts=now()
            column=TIMESTAMP_COL[state]
            self.execute(db,f"UPDATE orders SET status=?, {column}=?, updated_at=? WHERE id=?",(state,ts,ts,order_id))
            # Table turnover remains staff-managed, even after service/cancellation.

    def first_drink(self, order_id):
        with self.conn(True) as db:
            rows=self.rows(db,"SELECT * FROM orders WHERE id=?" + (" FOR UPDATE" if self.pg else ""),(order_id,))
            if not rows: raise ValueError("Order not found.")
            o=rows[0]
            if o["first_drink_at"]: return
            if o["status"] not in ("Accepted","Preparing","Ready","Served") or not o["accepted_at"]:
                raise ValueError("Accept the order first.")
            if not any(i["category"] in ("Coffee","Non-coffee") for i in json.loads(o["items"])):
                raise ValueError("No beverage in this order.")
            ts=now()
            self.execute(db,"UPDATE orders SET first_drink_at=?, updated_at=? WHERE id=?",(ts,ts,order_id))

    def waiting(self):
        with self.conn() as db:
            return self.rows(db,"SELECT * FROM nova_queue WHERE expires>? ORDER BY joined,owner",(now(),))

    def join(self,owner,size):
        uuid.UUID(owner)
        if size not in range(1,7):raise ValueError('Choose 1 to 6 guests.')
        with self.conn(True) as db:
            self._expire_holds(db)
            if self.rows(db,'SELECT id FROM cafe_tables WHERE hold_owner=?',(owner,)):return
            stamp=datetime.now(timezone.utc)
            self.execute(db,'INSERT INTO nova_queue VALUES(?,?,?,?) ON CONFLICT(owner) DO NOTHING',
                      (owner,size,stamp.isoformat(),(stamp+timedelta(hours=1)).isoformat(timespec='seconds')))
            self.allocate(db)

    def allocate(self,db):
        self.execute(db,"DELETE FROM nova_queue WHERE expires<=?",(now(),))
        queue=self.rows(db,"SELECT * FROM nova_queue ORDER BY joined,owner"+(" FOR UPDATE" if self.pg else ""))
        if not queue:return
        free=self.rows(db,"SELECT id,capacity FROM cafe_tables WHERE status='Available' ORDER BY capacity,id"+(" FOR UPDATE" if self.pg else ""))
        for party in queue:
            t=next((t for t in free if t['capacity']>=party['size']),None)
            if not t:continue
            free.remove(t)
            expires=(datetime.now(timezone.utc)+timedelta(minutes=self.hold_minutes)).isoformat(timespec='seconds')
            self.execute(db,"UPDATE cafe_tables SET status='Reserved',hold_owner=?,hold_until=?,updated_at=? WHERE id=? AND status='Available'",(party['owner'],expires,now(),t['id']))
            self.execute(db,'DELETE FROM nova_queue WHERE owner=?',(party['owner'],))

    def rate(self,oid,rating,ease,speed,comment):
        if any(n not in range(1,6) for n in [rating,ease,speed]):raise ValueError('Select all ratings.')
        with self.conn(True) as db:
            if not self.rows(db,"SELECT id FROM orders WHERE id=? AND status='Served'",(oid,)):raise ValueError('Complete the order first.')
            self.execute(db,'INSERT INTO nova_feedback VALUES(?,?,?,?,?,?) ON CONFLICT(order_id) DO NOTHING',(oid,rating,ease,speed,comment.strip()[:240],now()))

    def reviews(self,start,end):
        bounds=tuple(datetime(d.year,d.month,d.day,tzinfo=MYT).astimezone(timezone.utc).isoformat(timespec='seconds') for d in (start,end))
        with self.conn() as db:
            return self.rows(db,"SELECT * FROM nova_feedback WHERE recorded>=? AND recorded<? ORDER BY recorded DESC",bounds)

    def finish_station(self,oid,station):
        with self.conn(True) as db:
            row=self.rows(db,"SELECT * FROM orders WHERE id=?"+(" FOR UPDATE" if self.pg else ""),(oid,))[0]
            if row['status'] not in ('Preparing','Accepted'):return
            required={station_for(i) for i in json.loads(row['items'])}
            if station not in required:return
            self.execute(db,'INSERT INTO nova_stations VALUES(?,?,?) ON CONFLICT(order_id,station) DO NOTHING',(oid,station,now()))
            done={x['station'] for x in self.rows(db,'SELECT station FROM nova_stations WHERE order_id=?',(oid,))}
            stamp=now()
            ready=required<=done
            self.execute(db,'UPDATE orders SET preparing_at=COALESCE(preparing_at,?),status=?,ready_at=?,updated_at=? WHERE id=?',(stamp,'Ready' if ready else 'Preparing',stamp if ready else None,stamp,oid))

    def finished(self):
        with self.conn() as db:
            return {(r['order_id'],r['station']) for r in self.rows(db,"SELECT s.order_id,s.station FROM nova_stations s JOIN orders o ON s.order_id=o.id WHERE o.status IN ('Accepted','Preparing')")}

def station_for(item):
    return 'Drinks' if item['category'] in ('Coffee','Non-coffee','Add-on') else 'Food'
