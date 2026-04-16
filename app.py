from flask import Flask, render_template, request, redirect, url_for, session, send_file, flash
import sqlite3, os, smtplib, shutil, threading
from datetime import datetime, date, timedelta
from email.mime.multipart import MIMEMultipart
from email.mime.base import MIMEBase
from email.mime.text import MIMEText
from email import encoders
from functools import wraps

app = Flask(__name__)
app.secret_key = 'smartakril_secret_2026'

@app.context_processor
def inject_demo():
    return {'is_demo': session.get('is_demo', False)}
DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'stone.db')
PASSWORD = 'SmartAkril'
DEMO_PASSWORD = 'demo'
DEMO_MODE = True  # Отображать баннер DEMO
STATUSES = ['Предоплата внесена','Материал получен','В работе','Монтаж сделан','Закрыт','Отменён']
MONTHS = ['Январь','Февраль','Март','Апрель','Май','Июнь',
          'Июль','Август','Сентябрь','Октябрь','Ноябрь','Декабрь']
PRODUCT_TYPES = ['столешница','барная стойка','остров','подоконник',
                 'стеновая панель','мойка','доска','реставрация','нестандарт']
QUARTZ_SLABS = [
    ('Jumbo 3200×1600', 3200, 1600),
    ('Jumbo 3300×1650', 3300, 1650),
    ('Normal 3050×1440', 3050, 1440),
    ('Normal 3050×700',  3050, 700),
    ('Jumbo 3200×800',   3200, 800),
]
MAIL_TO   = os.environ.get('MAIL_TO','')
MAIL_FROM = os.environ.get('MAIL_FROM','')
MAIL_PASS = os.environ.get('MAIL_PASS','')

def get_db():
    conn = sqlite3.connect(DB, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA journal_mode=WAL")
    return conn

def init_db():
    conn = get_db(); c = conn.cursor()
    c.executescript('''
    CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value REAL);
    CREATE TABLE IF NOT EXISTS employees (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL, role TEXT, status TEXT DEFAULT "активен",
        phone TEXT, salary_type TEXT DEFAULT "сдельный", base_salary REAL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS orders (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        number TEXT UNIQUE NOT NULL, created_date TEXT NOT NULL,
        agreed_date TEXT, montage_date TEXT,
        client TEXT NOT NULL, phone TEXT, address TEXT,
        status TEXT DEFAULT "Черновик", comment TEXT,
        price_total REAL DEFAULT 0, closed_at TEXT, montage_done_at TEXT
    );
    CREATE TABLE IF NOT EXISTS order_payments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER NOT NULL, pay_date TEXT NOT NULL,
        amount REAL DEFAULT 0, method TEXT DEFAULT "нал", comment TEXT,
        FOREIGN KEY(order_id) REFERENCES orders(id)
    );
    CREATE TABLE IF NOT EXISTS order_materials (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER NOT NULL, article TEXT NOT NULL,
        material_type TEXT DEFAULT "акрил", slab_type TEXT,
        bought_qty REAL DEFAULT 0, bought_full INTEGER DEFAULT 0,
        bought_mm INTEGER DEFAULT 0, cost REAL DEFAULT 0, comment TEXT,
        FOREIGN KEY(order_id) REFERENCES orders(id)
    );
    CREATE TABLE IF NOT EXISTS elements (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER NOT NULL, material TEXT, product_type TEXT,
        sink_type TEXT, article TEXT, slab_type TEXT DEFAULT "Jumbo 3200x1600",
        sheets_full INTEGER DEFAULT 0, sheets_mm INTEGER DEFAULT 0,
        sheets_qty REAL DEFAULT 0, leftover_mm INTEGER DEFAULT 0,
        maker_id INTEGER, installer_id INTEGER, measurer_id INTEGER,
        mount_type TEXT DEFAULT "штат",
        radius_count INTEGER DEFAULT 0, bevel1 REAL DEFAULT 0,
        bevel2 REAL DEFAULT 0, groove_count INTEGER DEFAULT 0,
        gloss REAL DEFAULT 0, nonstandard_cost REAL DEFAULT 0,
        zp_maker REAL DEFAULT 0, zp_installer REAL DEFAULT 0,
        zp_helpers REAL DEFAULT 0, zp_extra REAL DEFAULT 0,
        FOREIGN KEY(order_id) REFERENCES orders(id)
    );
    CREATE TABLE IF NOT EXISTS element_helpers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        element_id INTEGER NOT NULL, employee_id INTEGER NOT NULL
    );
    CREATE TABLE IF NOT EXISTS consumables (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER NOT NULL, name TEXT,
        qty REAL DEFAULT 0, unit TEXT, price REAL DEFAULT 0
    );
    CREATE TABLE IF NOT EXISTS materials (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        article TEXT, move_date TEXT NOT NULL, move_type TEXT NOT NULL,
        sheets_full INTEGER DEFAULT 0, sheets_mm INTEGER DEFAULT 0,
        price_per_sheet REAL DEFAULT 0,
        order_id INTEGER DEFAULT NULL,
        auto_sync INTEGER DEFAULT 0, auto_generated INTEGER DEFAULT 0,
        supplier TEXT, comment TEXT
    );
    CREATE TABLE IF NOT EXISTS payments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        employee_id INTEGER NOT NULL, pay_date TEXT NOT NULL,
        pay_type TEXT NOT NULL, amount REAL DEFAULT 0, comment TEXT
    );
    CREATE TABLE IF NOT EXISTS penalties (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        pen_month INTEGER NOT NULL, pen_year INTEGER NOT NULL,
        reason TEXT NOT NULL, pct REAL DEFAULT 10,
        employee_id INTEGER, comment TEXT, created_date TEXT
    );
    CREATE TABLE IF NOT EXISTS bonus_snapshots (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        snap_month INTEGER NOT NULL, snap_year INTEGER NOT NULL,
        employee_id INTEGER NOT NULL, bonus_amount REAL DEFAULT 0,
        locked INTEGER DEFAULT 0,
        UNIQUE(snap_month, snap_year, employee_id)
    );
    CREATE TABLE IF NOT EXISTS stone_brands (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        material_type TEXT NOT NULL,
        name TEXT NOT NULL,
        UNIQUE(material_type, name)
    );
    CREATE TABLE IF NOT EXISTS stone_articles (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        brand_id INTEGER,
        article TEXT NOT NULL UNIQUE,
        FOREIGN KEY(brand_id) REFERENCES stone_brands(id)
    );
    CREATE TABLE IF NOT EXISTS audit_log (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        log_date TEXT NOT NULL, entity TEXT NOT NULL,
        entity_id INTEGER, action TEXT NOT NULL,
        old_val TEXT, new_val TEXT
    );
    CREATE TABLE IF NOT EXISTS order_extras (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER NOT NULL,
        employee_id INTEGER NOT NULL,
        amount REAL DEFAULT 0,
        comment TEXT,
        created_date TEXT,
        FOREIGN KEY(order_id) REFERENCES orders(id),
        FOREIGN KEY(employee_id) REFERENCES employees(id)
    );
    ''')
    for sql in [
        "ALTER TABLE elements ADD COLUMN zp_measurer REAL DEFAULT 0",
        "ALTER TABLE elements ADD COLUMN from_leftover_mm INTEGER DEFAULT 0",
        "ALTER TABLE orders ADD COLUMN price_total REAL DEFAULT 0",
        "ALTER TABLE orders ADD COLUMN montage_done_at TEXT",
        "ALTER TABLE orders ADD COLUMN montage_date TEXT",
        "ALTER TABLE elements ADD COLUMN article TEXT",
        "ALTER TABLE elements ADD COLUMN slab_type TEXT DEFAULT 'Jumbo 3200x1600'",
        "ALTER TABLE elements ADD COLUMN sheets_qty REAL DEFAULT 0",
        "ALTER TABLE elements ADD COLUMN leftover_mm INTEGER DEFAULT 0",
        "ALTER TABLE employees ADD COLUMN salary_type TEXT DEFAULT 'сдельный'",
        "ALTER TABLE employees ADD COLUMN base_salary REAL DEFAULT 0",
        "ALTER TABLE order_materials ADD COLUMN bought_qty REAL DEFAULT 0",
        "ALTER TABLE orders ADD COLUMN transport_cost REAL DEFAULT 0",
        "ALTER TABLE orders ADD COLUMN delivery_cost REAL DEFAULT 0",
        "ALTER TABLE materials ADD COLUMN order_id INTEGER DEFAULT NULL",
        "ALTER TABLE materials ADD COLUMN auto_generated INTEGER DEFAULT 0",
    ]:
        try: c.execute(sql)
        except: pass

    for k,v in [
        ("acrylic_sheet_area",2.7968),("acrylic_table_maker",9000),
        ("acrylic_window_maker",7000),("acrylic_sink_std",6000),
        ("acrylic_sink_vega",8000),("acrylic_sink_hard",10000),
        ("acrylic_board",500),("acrylic_restore",4000),
        ("acrylic_installer",2000),("acrylic_helpers_pool",2000),
        ("quartz_maker_m2",5300),("quartz_inst_1h",2000),("quartz_help_1h",1300),
        ("quartz_inst_2h",1600),("quartz_help_2h",850),
        ("quartz_inst_3h",1300),("quartz_help_3h",660),
        ("extra_radius",1000),("extra_bevel1",1000),("extra_bevel2",2000),
        ("extra_groove",1000),("extra_gloss",500),("measurer_fee",1000),
        ("bonus_pct",0.05),("master_bonus_share",0.30),
        ("equal_bonus_share",0.30),("prop_bonus_share",0.40),
        ("transport_per_km",15),
    ]:
        c.execute("INSERT OR IGNORE INTO settings VALUES(?,?)",(k,v))

    if c.execute("SELECT COUNT(*) FROM employees").fetchone()[0]==0:
        for n,r,st,b in [
            ("Илья","Изготовитель/замерщик","сдельный",0),
            ("Михаил","Установщик","сдельный",0),
            ("Алексей","Помощник","сдельный",0),
            ("Петр","Помощник","сдельный",0),
            ("Юра","Помощник","сдельный",0),
            ("Ильдар","Мастер цеха","оклад+сдельный",50000)]:
            c.execute("INSERT INTO employees(name,role,salary_type,base_salary) VALUES(?,?,?,?)",(n,r,st,b))
    # Бренды камня
    if c.execute("SELECT COUNT(*) FROM stone_brands").fetchone()[0]==0:
        for mt,names in [
            ('акрил',['HI-MACS','STARON','GRANDEX','STONECS','HANEX','DURASEIN','NEOMARM','PRIMAX','ПРОЧЕЕ']),
            ('кварц',['АВАРУС','AVANT','NOBLLE','QUANTRA','VICOSTONE','IMPERIAL','PRIMAX','STRATOS']),
        ]:
            for n in names:
                c.execute("INSERT OR IGNORE INTO stone_brands(material_type,name) VALUES(?,?)",(mt,n))
    conn.commit(); conn.close()

def get_settings():
    conn=get_db()
    r={x['key']:x['value'] for x in conn.execute("SELECT key,value FROM settings").fetchall()}
    conn.close(); return r

def slab_area(slab_type, material):
    if material=='акрил': return 3.68*0.76
    for name,w,h in QUARTZ_SLABS:
        if name==slab_type: return (w*h)/1_000_000
    return 5.12

def sheet_length_mm(slab_type, material):
    """Длина листа в мм для расчёта ЗП"""
    if material=='акрил': return 3680
    for name,w,h in QUARTZ_SLABS:
        if name==slab_type: return w
    return 3200

def sheets_to_float(full, mm, slab_type=None, material='акрил'):
    L = sheet_length_mm(slab_type, material)
    return int(full or 0) + int(mm or 0)/L

def calc_zp(el, n_helpers, S):
    mat=el.get('material',''); pt=el.get('product_type','')
    sink=el.get('sink_type',''); slab=el.get('slab_type','')
    sq=float(el.get('sheets_qty') or 0)
    lmm=int(el.get('leftover_mm') or 0)
    from_lo=int(el.get('from_leftover_mm') or 0)
    if sq>0 or from_lo>0:
        L=sheet_length_mm(slab,mat)
        total_mm = sq*L + from_lo  # листы + кусок из остатка
        used_mm = max(0.0, total_mm - lmm)  # минус то что осталось
        sheets = used_mm / L
    else:
        sheets=sheets_to_float(el.get('sheets_full',0),el.get('sheets_mm',0),slab,mat)
    area=sheets*slab_area(slab,mat)
    zm=0
    if el.get('maker_id'):
        if mat=='акрил':
            if pt in('столешница','остров','барная стойка'): zm=sheets*S.get('acrylic_table_maker',9000)
            elif pt in('подоконник','стеновая панель'): zm=sheets*S.get('acrylic_window_maker',7000)
            elif pt=='мойка':
                sk={'стандарт':'acrylic_sink_std','вега':'acrylic_sink_vega',
                    'сложная':'acrylic_sink_hard','щелевая':'acrylic_sink_hard'}
                zm=S.get(sk.get(sink,'acrylic_sink_std'),6000)
            elif pt=='доска': zm=S.get('acrylic_board',500)
            elif pt=='реставрация': zm=sheets*S.get('acrylic_restore',4000)
        elif mat=='кварц': zm=area*S.get('quartz_maker_m2',5300)
    zu=0
    if el.get('installer_id') and el.get('mount_type','штат')!='не нужен':
        if mat=='акрил':
            if pt not in('мойка','доска','нестандарт'): zu=sheets*S.get('acrylic_installer',2000)
        elif mat=='кварц':
            k='quartz_inst_3h' if n_helpers>=3 else 'quartz_inst_2h' if n_helpers==2 else 'quartz_inst_1h'
            zu=area*S.get(k,2000)
    zh=0
    # Помощники получают ЗП только если есть установщик (монтажные работы)
    has_montage = el.get('installer_id') and el.get('mount_type','штат')!='не нужен'
    if n_helpers>0 and has_montage:
        if mat=='акрил': zh=sheets*S.get('acrylic_helpers_pool',2000)
        elif mat=='кварц':
            k='quartz_help_3h' if n_helpers>=3 else 'quartz_help_2h' if n_helpers==2 else 'quartz_help_1h'
            zh=area*S.get(k,1300)*n_helpers
    ze=((el.get('radius_count') or 0)*S.get('extra_radius',1000)+
        (el.get('bevel1') or 0)*S.get('extra_bevel1',1000)+
        (el.get('bevel2') or 0)*S.get('extra_bevel2',2000)+
        (el.get('groove_count') or 0)*S.get('extra_groove',1000)+
        (el.get('gloss') or 0)*S.get('extra_gloss',500))
    # Замер
    zmeas=S.get('measurer_fee',1000) if el.get('measurer_id') else 0
    return round(zm),round(zu),round(zh),round(ze),round(zmeas)

def audit(conn, entity, entity_id, action, old_val='', new_val=''):
    try:
        conn.execute(
            "INSERT INTO audit_log(log_date,entity,entity_id,action,old_val,new_val) VALUES(?,?,?,?,?,?)",
            (datetime.now().strftime('%Y-%m-%d %H:%M'),entity,entity_id,action,
             str(old_val)[:400],str(new_val)[:400]))
    except: pass

def sync_materials_for_order(conn, order_id, new_status, old_status):
    return auto_materials(conn, order_id, old_status, new_status)

def auto_materials(conn, order_id, old_status, new_status):
    """Автоматически создаёт движения на складе при смене статуса заказа"""
    order = conn.execute("SELECT * FROM orders WHERE id=?",(order_id,)).fetchone()
    today = date.today().strftime('%Y-%m-%d')

    # При переходе в "Материал получен" или "В работе" — оприходовать закупленное
    if new_status in ('Материал получен','В работе') and old_status not in('Материал получен','В работе','Монтаж сделан','Закрыт'):
        conn.execute("DELETE FROM materials WHERE order_id=? AND auto_generated=1 AND move_type='приход'",(order_id,))
        mats = conn.execute("SELECT * FROM order_materials WHERE order_id=?",(order_id,)).fetchall()
        for m in mats:
            bq = m['bought_qty'] if (m['bought_qty'] and m['bought_qty']>0) else ((m['bought_full'] or 0)+(m['bought_mm'] or 0)/3680.0)
            if bq>0:
                full=int(bq); mm=int(round((bq-full)*3680))
                conn.execute("INSERT INTO materials(article,move_date,move_type,sheets_full,sheets_mm,price_per_sheet,order_id,supplier,comment,auto_generated) VALUES(?,?,?,?,?,?,?,?,?,1)",
                             (m['article'],today,'приход',full,mm,
                              round(m['cost']/bq) if bq>0 else 0,
                              order_id,f'Заказ {order["number"]}',f'Закупка для заказа {order["number"]}'))

    # При переходе в "Монтаж сделан" или "Закрыт" — списать потраченное
    if new_status in('Монтаж сделан','Закрыт') and old_status not in('Монтаж сделан','Закрыт'):
        conn.execute("DELETE FROM materials WHERE order_id=? AND auto_generated=1 AND move_type='расход'",(order_id,))
        elements = conn.execute("SELECT * FROM elements WHERE order_id=?",(order_id,)).fetchall()
        # Группируем расход по артикулу
        used = {}
        for el in elements:
            art = el['article'] or el['material'] or ''
            if not art: continue
            sq = float(el['sheets_qty'] or 0)
            lmm = int(el['leftover_mm'] or 0)
            # from_leftover_mm НЕ учитываем в расходе склада — этот материал уже был списан
            if sq > 0:
                L = sheet_length_mm(el['slab_type'], el['material'])
                net_mm = max(0, sq*L - lmm)
                net_qty = net_mm/L
            else:
                net_qty = sheets_to_float(el['sheets_full'],el['sheets_mm'],el['slab_type'],el['material'])
            if net_qty>0:
                used[art] = used.get(art,0) + net_qty
        for art, qty in used.items():
            full=int(qty); mm=int(round((qty-full)*3680))
            conn.execute("INSERT INTO materials(article,move_date,move_type,sheets_full,sheets_mm,order_id,comment,auto_generated) VALUES(?,?,?,?,?,?,?,1)",
                         (art,today,'расход',full,mm,order_id,f'Потрачено заказ {order["number"]}'))

def login_required(f):
    @wraps(f)
    def d(*a,**kw):
        if not session.get('logged_in'): return redirect(url_for('login',next=request.url))
        return f(*a,**kw)
    return d

# ── EMAIL BACKUP ──────────────────────────────────────────────
def send_backup_email():
    if not all([MAIL_TO,MAIL_FROM,MAIL_PASS]): return False
    try:
        bak=DB+'.bak'; shutil.copy2(DB,bak)
        msg=MIMEMultipart()
        msg['From']=MAIL_FROM; msg['To']=MAIL_TO
        msg['Subject']=f'SmartAkril резервная копия {date.today().strftime("%d.%m.%Y")}'
        msg.attach(MIMEText(f'Резервная копия БД SmartAkril за {date.today().strftime("%d.%m.%Y")}','plain','utf-8'))
        with open(bak,'rb') as f:
            p=MIMEBase('application','octet-stream'); p.set_payload(f.read())
            encoders.encode_base64(p)
            p.add_header('Content-Disposition',f'attachment; filename="smartakril_{date.today().strftime("%Y%m%d")}.db"')
            msg.attach(p)
        with smtplib.SMTP_SSL('smtp.gmail.com',465) as s:
            s.login(MAIL_FROM,MAIL_PASS); s.send_message(msg)
        os.remove(bak); return True
    except Exception as e:
        app.logger.error(f"Backup failed: {e}"); return False

def start_scheduler():
    def loop():
        import time
        while True:
            now=datetime.now()
            nxt=now.replace(hour=2,minute=0,second=0,microsecond=0)
            if nxt<=now: nxt+=timedelta(days=1)
            time.sleep((nxt-now).total_seconds())
            send_backup_email()
    threading.Thread(target=loop,daemon=True).start()

# ── AUTH ──────────────────────────────────────────────────────
@app.route('/login',methods=['GET','POST'])
def login():
    if request.method=='POST':
        pwd=request.form.get('password','')
        if pwd==PASSWORD or pwd==DEMO_PASSWORD:
            session['logged_in']=True
            session['is_demo']=(pwd==DEMO_PASSWORD)
            return redirect(request.form.get('next') or '/')
        return render_template('login.html',error='Неверный пароль')
    return render_template('login.html',error=None)

@app.route('/logout')
def logout(): session.clear(); return redirect('/login')

# ── ЗАКАЗЫ ────────────────────────────────────────────────────
@app.route('/')
@login_required
def index(): return redirect('/orders')

@app.route('/orders')
@login_required
def orders_list():
    conn=get_db()
    q=request.args.get('q','').strip(); sf=request.args.get('status','')
    where='1=1'; params=[]
    if q:
        where+=" AND (LOWER(o.number) LIKE LOWER(?) OR LOWER(o.client) LIKE LOWER(?) OR LOWER(o.address) LIKE LOWER(?))"
        params+=[f'%{q}%']*3
    if sf == '!closed':
        where+=" AND o.status NOT IN ('Закрыт','Отменён')"
    elif sf:
        where+=f" AND o.status=?"; params.append(sf)
    orders=conn.execute(f'''SELECT o.*,
        COALESCE((SELECT SUM(amount) FROM order_payments WHERE order_id=o.id),0) as paid,
        COALESCE((SELECT SUM(zp_maker+zp_installer+zp_helpers+zp_extra+COALESCE(zp_measurer,0)) FROM elements WHERE order_id=o.id),0) as total_zp,
        COALESCE((SELECT SUM(qty*price) FROM consumables WHERE order_id=o.id),0) as total_cons,
        COALESCE((SELECT SUM(cost) FROM order_materials WHERE order_id=o.id),0) as total_mat,
        COALESCE((SELECT SUM(amount) FROM order_extras WHERE order_id=o.id),0) as total_extras
        FROM orders o WHERE {where} ORDER BY o.created_date DESC''',params).fetchall()
    today=date.today().strftime('%Y-%m-%d')
    overdue_count=sum(1 for o in orders if o['agreed_date'] and o['agreed_date']<today and o['status'] not in('Закрыт','Отменён'))
    conn.close()
    return render_template('orders.html',orders=orders,today=today,
        search=q,status_f=sf,statuses=STATUSES,overdue_count=overdue_count)

@app.route('/orders/new',methods=['GET','POST'])
@login_required
def order_new():
    if request.method=='POST':
        f=request.form; num=f['number'].strip()
        conn=get_db()
        if conn.execute("SELECT id FROM orders WHERE number=?",(num,)).fetchone():
            conn.close()
            return render_template('order_form.html',error=f"Заказ {num} уже существует!",
                form=f,edit=False,today=date.today().strftime('%Y-%m-%d'),statuses=STATUSES)
        conn.execute('INSERT INTO orders(number,created_date,agreed_date,montage_date,client,phone,address,status,price_total,transport_cost,comment) VALUES(?,?,?,?,?,?,?,?,?,?,?)',
            (num,f['created_date'],f.get('agreed_date') or None,f.get('montage_date') or None,
             f['client'],f.get('phone',''),f.get('address',''),f.get('status','Черновик'),
             float(f.get('price_total') or 0),float(f.get('transport_cost') or 0),f.get('comment','')))
        oid=conn.execute("SELECT id FROM orders WHERE number=?",(num,)).fetchone()['id']
        audit(conn,'order',oid,'create',new_val=f'{num} | {f["client"]} | {f.get("price_total",0)}₽')
        conn.commit(); conn.close(); return redirect('/orders')
    return render_template('order_form.html',form={},edit=False,error=None,
        today=date.today().strftime('%Y-%m-%d'),statuses=STATUSES)

@app.route('/orders/<int:oid>/edit',methods=['GET','POST'])
@login_required
def order_edit(oid):
    conn=get_db(); order=conn.execute("SELECT * FROM orders WHERE id=?",(oid,)).fetchone()
    if request.method=='POST':
        f=request.form; ns=f.get('status','Черновик')
        old_status=order['status']
        ca=order['closed_at']; ma=order['montage_done_at']
        if ns=='Закрыт' and old_status!='Закрыт': ca=datetime.now().strftime('%Y-%m-%d')
        elif ns!='Закрыт': ca=None
        if ns=='Монтаж сделан' and old_status not in('Монтаж сделан','Закрыт'):
            ma=f.get('montage_date') or f.get('created_date') or datetime.now().strftime('%Y-%m-%d')
        elif ns not in('Монтаж сделан','Закрыт'): ma=None
        conn.execute('UPDATE orders SET created_date=?,agreed_date=?,montage_date=?,client=?,phone=?,address=?,status=?,price_total=?,transport_cost=?,comment=?,closed_at=?,montage_done_at=? WHERE id=?',
            (f['created_date'],f.get('agreed_date') or None,f.get('montage_date') or None,
             f['client'],f.get('phone',''),f.get('address',''),ns,
             float(f.get('price_total') or 0),float(f.get('transport_cost') or 0),f.get('comment',''),ca,ma,oid))
        # Автоматическое движение склада
        if ns != old_status:
            auto_materials(conn, oid, old_status, ns)
        changes=[]
        if old_status!=ns: changes.append(f'статус: {old_status}→{ns}')
        if abs((order['price_total'] or 0)-float(f.get('price_total') or 0))>0.5:
            changes.append(f'цена: {order["price_total"]:.0f}→{f.get("price_total")}')
        if changes: audit(conn,'order',oid,'edit',new_val=', '.join(changes))
        conn.commit(); conn.close(); return redirect(f'/orders/{oid}')
    conn.close()
    return render_template('order_form.html',form=order,edit=True,error=None,
        today=date.today().strftime('%Y-%m-%d'),statuses=STATUSES)

@app.route('/orders/<int:oid>/delivery', methods=['POST'])
@login_required
def order_save_delivery(oid):
    conn = get_db()
    cost = float(request.form.get('delivery_cost') or 0)
    conn.execute("UPDATE orders SET delivery_cost=? WHERE id=?", (cost, oid))
    conn.commit(); conn.close()
    return redirect(f'/orders/{oid}')


@app.route('/orders/<int:oid>/transport', methods=['POST'])
@login_required
def order_save_transport(oid):
    conn = get_db()
    cost = float(request.form.get('transport_cost') or 0)
    conn.execute("UPDATE orders SET transport_cost=? WHERE id=?", (cost, oid))
    conn.commit(); conn.close()
    return redirect(f'/orders/{oid}')


@app.route('/orders/<int:oid>/delete',methods=['POST'])
@login_required
def order_delete(oid):
    conn=get_db()
    order=conn.execute("SELECT number FROM orders WHERE id=?",(oid,)).fetchone()
    if order:
        # Удаляем всё связанное
        conn.execute("DELETE FROM element_helpers WHERE element_id IN (SELECT id FROM elements WHERE order_id=?)",(oid,))
        conn.execute("DELETE FROM elements WHERE order_id=?",(oid,))
        conn.execute("DELETE FROM order_payments WHERE order_id=?",(oid,))
        conn.execute("DELETE FROM order_materials WHERE order_id=?",(oid,))
        conn.execute("DELETE FROM consumables WHERE order_id=?",(oid,))
        conn.execute("DELETE FROM materials WHERE order_id=? AND auto_generated=1",(oid,))
        conn.execute("DELETE FROM order_extras WHERE order_id=?",(oid,))
        audit(conn,'order',oid,'delete',old_val=f'Заказ {order["number"]} удалён')
        conn.execute("DELETE FROM orders WHERE id=?",(oid,))
        conn.commit()
    conn.close()
    return redirect('/orders')

@app.route('/orders/<int:oid>', methods=['GET','POST'])
@login_required
def order_detail(oid):
    conn=get_db()
    if request.method=='POST':
        f=request.form; order=conn.execute("SELECT * FROM orders WHERE id=?",(oid,)).fetchone()
        ns=f.get('status',order['status'])
        old_status=order['status']
        ca=order['closed_at']; ma=order['montage_done_at']
        if ns=='Закрыт' and old_status!='Закрыт': ca=f.get('montage_date') or datetime.now().strftime('%Y-%m-%d')
        elif ns!='Закрыт': ca=None
        if ns=='Монтаж сделан' and old_status not in('Монтаж сделан','Закрыт'):
            ma=f.get('montage_date') or f.get('created_date') or datetime.now().strftime('%Y-%m-%d')
        elif ns not in('Монтаж сделан','Закрыт'): ma=None
        conn.execute('UPDATE orders SET number=?,created_date=?,agreed_date=?,montage_date=?,client=?,phone=?,address=?,status=?,price_total=?,transport_cost=?,comment=?,closed_at=?,montage_done_at=? WHERE id=?',
            (f.get('number',order['number']),f['created_date'],f.get('agreed_date') or None,f.get('montage_date') or None,
             f['client'],f.get('phone',''),f.get('address',''),ns,
             float(f.get('price_total') or 0),float(f.get('transport_cost') or 0),f.get('comment',''),ca,ma,oid))
        if ns != old_status:
            auto_materials(conn, oid, old_status, ns)
        audit(conn,'order',oid,'edit',new_val=f'статус:{old_status}→{ns}' if old_status!=ns else 'правка')
        conn.commit(); conn.close()
        return redirect(f'/orders/{oid}')
    order=conn.execute("SELECT * FROM orders WHERE id=?",(oid,)).fetchone()
    if not order: conn.close(); return redirect('/orders')
    elements=conn.execute('''SELECT el.*,em.name as maker_name,ei.name as installer_name,ez.name as measurer_name
        FROM elements el LEFT JOIN employees em ON el.maker_id=em.id
        LEFT JOIN employees ei ON el.installer_id=ei.id
        LEFT JOIN employees ez ON el.measurer_id=ez.id
        WHERE el.order_id=? ORDER BY el.id''',(oid,)).fetchall()
    hmap={}
    for el in elements:
        hmap[el['id']]=[h['name'] for h in conn.execute(
            'SELECT e.name FROM element_helpers eh JOIN employees e ON eh.employee_id=e.id WHERE eh.element_id=?',
            (el['id'],)).fetchall()]
    order_mats=conn.execute("SELECT * FROM order_materials WHERE order_id=? ORDER BY id",(oid,)).fetchall()
    mat_summary={}
    for m in order_mats:
        art=m['article']
        if art not in mat_summary:
            mat_summary[art]={'bought_qty':0,'cost':0,'slab_type':m['slab_type'],'material_type':m['material_type'],'used_qty':0}
        bq=m['bought_qty'] if (m['bought_qty'] and m['bought_qty']>0) else ((m['bought_full'] or 0)+(m['bought_mm'] or 0)/3680.0)
        mat_summary[art]['bought_qty']+=bq
        mat_summary[art]['cost']+=m['cost'] or 0
    for el in elements:
        art=el['article'] or ''
        if art and art in mat_summary:
            sl=el['slab_type'] or mat_summary[art]['slab_type']
            if el['sheets_qty'] and el['sheets_qty']>0:
                mat_summary[art]['used_qty']+=float(el['sheets_qty'])
            else:
                mat_summary[art]['used_qty']+=sheets_to_float(el['sheets_full'],el['sheets_mm'],sl,mat_summary[art]['material_type'])
    consumables=conn.execute("SELECT * FROM consumables WHERE order_id=?",(oid,)).fetchall()
    extras=conn.execute('''SELECT oe.*,e.name as emp_name FROM order_extras oe
        JOIN employees e ON oe.employee_id=e.id WHERE oe.order_id=? ORDER BY oe.id''',(oid,)).fetchall()
    opays=conn.execute("SELECT * FROM order_payments WHERE order_id=? ORDER BY pay_date",(oid,)).fetchall()
    employees=conn.execute("SELECT * FROM employees WHERE status='активен' ORDER BY name").fetchall()
    audit_records=conn.execute("SELECT * FROM audit_log WHERE entity='order' AND entity_id=? ORDER BY id DESC LIMIT 15",(oid,)).fetchall()
    total_mat=sum(m['cost'] for m in order_mats)
    total_zp=sum((e['zp_maker'] or 0)+(e['zp_installer'] or 0)+(e['zp_helpers'] or 0)+(e['zp_extra'] or 0)+(e['zp_measurer'] or 0) for e in elements)
    total_cons=sum((c['qty'] or 0)*(c['price'] or 0) for c in consumables)
    total_extras=sum(ex['amount'] or 0 for ex in extras)
    transport_cost=order['transport_cost'] or 0
    delivery_cost=order['delivery_cost'] if 'delivery_cost' in order.keys() else 0
    delivery_cost=delivery_cost or 0
    total_price=order['price_total'] or 0
    total_paid=sum(p['amount'] or 0 for p in opays)
    margin=total_price-total_mat-total_zp-total_cons-total_extras-transport_cost-delivery_cost
    S=get_settings()
    brands=conn.execute("SELECT * FROM stone_brands ORDER BY material_type,name").fetchall()
    all_articles=conn.execute("SELECT sa.article,sb.name as brand,sb.material_type FROM stone_articles sa JOIN stone_brands sb ON sa.brand_id=sb.id ORDER BY sa.article").fetchall()
    conn.close()
    return render_template('order_detail.html',order=order,elements=elements,hmap=hmap,
        brands=brands,all_articles=all_articles,
        order_mats=order_mats,mat_summary=mat_summary,consumables=consumables,
        opays=opays,employees=employees,audit_records=audit_records,
        extras=extras,total_extras=total_extras,delivery_cost=delivery_cost,
        total_mat=total_mat,total_zp=total_zp,total_cons=total_cons,
        total_price=total_price,total_paid=total_paid,margin=margin,transport_cost=transport_cost,
        today=date.today().strftime('%Y-%m-%d'),
        quartz_slabs=[s[0] for s in QUARTZ_SLABS],
        product_types=PRODUCT_TYPES, S=S)

@app.route('/orders/<int:oid>/pay',methods=['POST'])
@login_required
def order_pay(oid):
    f=request.form; conn=get_db()
    conn.execute("INSERT INTO order_payments(order_id,pay_date,amount,method,comment) VALUES(?,?,?,?,?)",
        (oid,f['pay_date'],float(f.get('amount') or 0),f.get('method','нал'),f.get('comment','')))
    audit(conn,'order',oid,'оплата',new_val=f'{f.get("amount")}₽ {f.get("method")} {f.get("pay_date")}')
    conn.commit(); conn.close(); return redirect(f'/orders/{oid}')

@app.route('/order_payments/<int:pid>/edit',methods=['POST'])
@login_required
def order_pay_edit(pid):
    f=request.form; conn=get_db()
    pay=conn.execute("SELECT * FROM order_payments WHERE id=?",(pid,)).fetchone()
    oid=pay['order_id']; old_amt=pay['amount']
    conn.execute("UPDATE order_payments SET pay_date=?,amount=?,method=?,comment=? WHERE id=?",
        (f['pay_date'],float(f.get('amount') or 0),f.get('method','нал'),f.get('comment',''),pid))
    audit(conn,'order',oid,'правка_оплаты',old_val=f'{old_amt:.0f}₽',new_val=f'{f.get("amount")}₽')
    conn.commit(); conn.close(); return redirect(f'/orders/{oid}')

@app.route('/order_payments/<int:pid>/delete',methods=['POST'])
@login_required
def order_pay_delete(pid):
    conn=get_db(); p=conn.execute("SELECT order_id FROM order_payments WHERE id=?",(pid,)).fetchone()
    oid=p['order_id']; conn.execute("DELETE FROM order_payments WHERE id=?",(pid,))
    conn.commit(); conn.close(); return redirect(f'/orders/{oid}')

# ── МАТЕРИАЛЫ ЗАКАЗА ─────────────────────────────────────────
@app.route('/orders/<int:oid>/materials/add',methods=['POST'])
@login_required
def order_mat_add(oid):
    f=request.form; conn=get_db()
    bq=float(f.get('bought_qty') or 0)
    cost=float(f.get('cost') or 0)
    conn.execute("INSERT INTO order_materials(order_id,article,material_type,slab_type,bought_qty,cost,comment) VALUES(?,?,?,?,?,?,?)",
        (oid,f.get('article','').upper().strip(),f.get('material_type','акрил'),f.get('slab_type',''),bq,cost,f.get('comment','')))
    # Если заказ уже "В работе" — сразу добавить на склад
    order=conn.execute("SELECT * FROM orders WHERE id=?",(oid,)).fetchone()
    if order['status'] in ('Материал получен','В работе','Монтаж сделан','Закрыт') and bq>0:
        full=int(bq); mm=int(round((bq-full)*3680))
        conn.execute("INSERT INTO materials(article,move_date,move_type,sheets_full,sheets_mm,price_per_sheet,order_id,supplier,comment,auto_generated) VALUES(?,?,?,?,?,?,?,?,?,1)",
            (f.get('article',''),date.today().strftime('%Y-%m-%d'),'приход',full,mm,
             round(cost/bq) if bq>0 else 0,oid,f'Заказ {order["number"]}',f'Закупка для заказа {order["number"]}'))
    conn.commit(); conn.close(); return redirect(f'/orders/{oid}')

@app.route('/order_materials/<int:mid>/edit',methods=['POST'])
@login_required
def order_mat_edit(mid):
    f=request.form; conn=get_db()
    m=conn.execute("SELECT order_id FROM order_materials WHERE id=?",(mid,)).fetchone()
    oid=m['order_id']
    conn.execute("UPDATE order_materials SET article=?,material_type=?,slab_type=?,bought_qty=?,cost=?,comment=? WHERE id=?",
        (f.get('article','').upper().strip(),f.get('material_type','акрил'),f.get('slab_type',''),
         float(f.get('bought_qty') or 0),float(f.get('cost') or 0),f.get('comment',''),mid))
    conn.commit(); conn.close(); return redirect(f'/orders/{oid}')

@app.route('/order_materials/<int:mid>/delete',methods=['POST'])
@login_required
def order_mat_delete(mid):
    conn=get_db(); m=conn.execute("SELECT order_id FROM order_materials WHERE id=?",(mid,)).fetchone()
    oid=m['order_id']
    conn.execute("DELETE FROM order_materials WHERE id=?",(mid,))
    # Пересинхронизировать склад
    order=conn.execute("SELECT * FROM orders WHERE id=?",(oid,)).fetchone()
    if order['status'] in ('Материал получен','В работе','Монтаж сделан','Закрыт'):
        conn.execute("DELETE FROM materials WHERE order_id=? AND auto_generated=1 AND move_type='приход'",(oid,))
        for mt in conn.execute("SELECT * FROM order_materials WHERE order_id=?",(oid,)).fetchall():
            bq=mt['bought_qty'] if (mt['bought_qty'] and mt['bought_qty']>0) else 0
            if bq>0:
                full=int(bq); mm=int(round((bq-full)*3680))
                conn.execute("INSERT INTO materials(article,move_date,move_type,sheets_full,sheets_mm,price_per_sheet,order_id,supplier,comment,auto_generated) VALUES(?,?,?,?,?,?,?,?,?,1)",
                    (mt['article'],date.today().strftime('%Y-%m-%d'),'приход',full,mm,
                     round(mt['cost']/bq) if bq>0 else 0,oid,f'Заказ {order["number"]}',f'Закупка для заказа {order["number"]}'))
    conn.commit(); conn.close(); return redirect(f'/orders/{oid}')

# ── ЭЛЕМЕНТЫ ─────────────────────────────────────────────────
def _save_element(conn, oid, f, el_id=None):
    S=get_settings()
    el={k:f.get(k,'') for k in['material','product_type','sink_type','mount_type','article','slab_type']}
    el['sheets_qty']=float(f.get('sheets_qty') or 0)
    el['leftover_mm']=int(f.get('leftover_mm') or 0)
    el['from_leftover_mm']=int(f.get('from_leftover_mm') or 0)
    el['maker_id']=int(f['maker_id']) if f.get('maker_id') else None
    el['installer_id']=int(f['installer_id']) if f.get('installer_id') else None
    el['measurer_id']=int(f['measurer_id']) if f.get('measurer_id') else None
    el['radius_count']=int(f.get('radius_count') or 0)
    el['bevel1']=float(f.get('bevel1') or 0); el['bevel2']=float(f.get('bevel2') or 0)
    el['groove_count']=int(f.get('groove_count') or 0); el['gloss']=float(f.get('gloss') or 0)
    hids=[int(h) for h in f.getlist('helper_ids') if h]
    zm,zu,zh,ze,zmeas=calc_zp(el,len(hids),S)
    cur=conn.cursor()
    vals=(el['material'],el['product_type'],el['sink_type'],el['article'],el['slab_type'],
          el['sheets_qty'],el['leftover_mm'],el['from_leftover_mm'],el['maker_id'],el['installer_id'],el['measurer_id'],
          el['mount_type'],el['radius_count'],el['bevel1'],el['bevel2'],el['groove_count'],
          el['gloss'],float(f.get('nonstandard_cost') or 0),zm,zu,zh,ze,zmeas)
    if el_id:
        cur.execute('''UPDATE elements SET material=?,product_type=?,sink_type=?,article=?,slab_type=?,
            sheets_qty=?,leftover_mm=?,from_leftover_mm=?,maker_id=?,installer_id=?,measurer_id=?,mount_type=?,
            radius_count=?,bevel1=?,bevel2=?,groove_count=?,gloss=?,nonstandard_cost=?,
            zp_maker=?,zp_installer=?,zp_helpers=?,zp_extra=?,zp_measurer=? WHERE id=?''',vals+(el_id,))
        cur.execute("DELETE FROM element_helpers WHERE element_id=?",(el_id,))
    else:
        cur.execute('''INSERT INTO elements(order_id,material,product_type,sink_type,article,slab_type,
            sheets_qty,leftover_mm,from_leftover_mm,maker_id,installer_id,measurer_id,mount_type,
            radius_count,bevel1,bevel2,groove_count,gloss,nonstandard_cost,
            zp_maker,zp_installer,zp_helpers,zp_extra,zp_measurer) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',(oid,)+vals)
        el_id=cur.lastrowid
    for hid in hids: cur.execute("INSERT INTO element_helpers(element_id,employee_id) VALUES(?,?)",(el_id,hid))
    conn.commit()

@app.route('/orders/<int:oid>/elements/add',methods=['POST'])
@login_required
def element_add(oid):
    conn=get_db(); _save_element(conn,oid,request.form); conn.close()
    return redirect(f'/orders/{oid}')

@app.route('/elements/<int:el_id>/edit',methods=['GET','POST'])
@login_required
def element_edit(el_id):
    conn=get_db(); el=conn.execute("SELECT * FROM elements WHERE id=?",(el_id,)).fetchone()
    oid=el['order_id']
    if request.method=='POST':
        _save_element(conn,oid,request.form,el_id=el_id); conn.close()
        return redirect(f'/orders/{oid}')
    hids=[h['employee_id'] for h in conn.execute("SELECT employee_id FROM element_helpers WHERE element_id=?",(el_id,)).fetchall()]
    employees=conn.execute("SELECT * FROM employees WHERE status='активен' ORDER BY name").fetchall()
    order=conn.execute("SELECT * FROM orders WHERE id=?",(oid,)).fetchone()
    mats=conn.execute("SELECT DISTINCT article FROM order_materials WHERE order_id=?",(oid,)).fetchall()
    brands=conn.execute("SELECT * FROM stone_brands ORDER BY material_type,name").fetchall()
    all_articles_db=conn.execute("SELECT sa.article,sb.name as brand,sb.material_type FROM stone_articles sa JOIN stone_brands sb ON sa.brand_id=sb.id ORDER BY sa.article").fetchall()
    conn.close()
    return render_template('element_edit.html',el=el,hids=hids,employees=employees,
        order=order,order_articles=[m['article'] for m in mats],brands=brands,all_articles=all_articles_db,
        quartz_slabs=[s[0] for s in QUARTZ_SLABS],product_types=PRODUCT_TYPES)

@app.route('/elements/<int:el_id>/delete',methods=['POST'])
@login_required
def element_delete(el_id):
    conn=get_db(); el=conn.execute("SELECT order_id FROM elements WHERE id=?",(el_id,)).fetchone()
    oid=el['order_id']
    conn.execute("DELETE FROM element_helpers WHERE element_id=?",(el_id,))
    conn.execute("DELETE FROM elements WHERE id=?",(el_id,))
    conn.commit(); conn.close(); return redirect(f'/orders/{oid}')

# ── РАСХОДНИКИ ───────────────────────────────────────────────
@app.route('/orders/<int:oid>/consumables/add',methods=['POST'])
@login_required
def consumable_add(oid):
    f=request.form; conn=get_db()
    conn.execute("INSERT INTO consumables(order_id,name,qty,unit,price) VALUES(?,?,?,?,?)",
        (oid,f.get('name',''),float(f.get('qty') or 0),f.get('unit',''),float(f.get('price') or 0)))
    conn.commit(); conn.close(); return redirect(f'/orders/{oid}')

@app.route('/consumables/<int:cid>/edit',methods=['POST'])
@login_required
def consumable_edit(cid):
    f=request.form; conn=get_db()
    c=conn.execute("SELECT order_id FROM consumables WHERE id=?",(cid,)).fetchone()
    oid=c['order_id']
    conn.execute("UPDATE consumables SET name=?,qty=?,unit=?,price=? WHERE id=?",
        (f.get('name',''),float(f.get('qty') or 0),f.get('unit',''),float(f.get('price') or 0),cid))
    conn.commit(); conn.close(); return redirect(f'/orders/{oid}')

@app.route('/consumables/<int:cid>/delete',methods=['POST'])
@login_required
def consumable_delete(cid):
    conn=get_db(); c=conn.execute("SELECT order_id FROM consumables WHERE id=?",(cid,)).fetchone()
    oid=c['order_id']; conn.execute("DELETE FROM consumables WHERE id=?",(cid,))
    conn.commit(); conn.close(); return redirect(f'/orders/{oid}')

# ── ОСТАТКИ → СКЛАД ──────────────────────────────────────────
@app.route('/orders/<int:oid>/remainder/confirm',methods=['POST'])
@login_required
def order_remainder_confirm(oid):
    f=request.form; conn=get_db()
    article=f.get('article'); qty=float(f.get('qty') or 0)
    action=f.get('action','warehouse')
    if qty>0.001 and action=='warehouse':
        full=int(qty); mm=int(round((qty-full)*3680))
        num=conn.execute("SELECT number FROM orders WHERE id=?",(oid,)).fetchone()['number']
        comment=f.get('comment','') or f'Остаток с заказа {num}'
        conn.execute("INSERT INTO materials(article,move_date,move_type,sheets_full,sheets_mm,order_id,comment,auto_generated) VALUES(?,?,?,?,?,?,?,1)",
            (article,date.today().strftime('%Y-%m-%d'),'приход',full,mm,oid,comment))
        audit(conn,'order',oid,'остаток',new_val=f'{article} {qty:.2f}л → склад')
        conn.commit()
    conn.close(); return redirect(f'/orders/{oid}')

# ── ДОПЛАТЫ К ЗАКАЗУ ─────────────────────────────────────────
@app.route('/orders/<int:oid>/extras/add', methods=['POST'])
@login_required
def order_extra_add(oid):
    f = request.form; conn = get_db()
    employee_id = int(f['employee_id']) if f.get('employee_id') else None
    amount = float(f.get('amount') or 0)
    if employee_id and amount:
        conn.execute(
            "INSERT INTO order_extras(order_id,employee_id,amount,comment,created_date) VALUES(?,?,?,?,?)",
            (oid, employee_id, amount, f.get('comment',''), date.today().strftime('%Y-%m-%d')))
        conn.commit()
    conn.close()
    return redirect(f'/orders/{oid}')

@app.route('/order_extras/<int:eid>/delete', methods=['POST'])
@login_required
def order_extra_delete(eid):
    conn = get_db()
    ex = conn.execute("SELECT order_id FROM order_extras WHERE id=?", (eid,)).fetchone()
    oid = ex['order_id']
    conn.execute("DELETE FROM order_extras WHERE id=?", (eid,))
    conn.commit(); conn.close()
    return redirect(f'/orders/{oid}')

@app.route('/order_extras/<int:eid>/edit', methods=['POST'])
@login_required
def order_extra_edit(eid):
    f = request.form; conn = get_db()
    ex = conn.execute("SELECT order_id FROM order_extras WHERE id=?", (eid,)).fetchone()
    oid = ex['order_id']
    conn.execute("UPDATE order_extras SET employee_id=?,amount=?,comment=? WHERE id=?",
        (int(f['employee_id']),float(f.get('amount') or 0),f.get('comment',''),eid))
    conn.commit(); conn.close()
    return redirect(f'/orders/{oid}')


# ── ЗАРПЛАТА ─────────────────────────────────────────────────
def get_order_participants(conn, order_ids):
    """Возвращает множество employee_id всех участников в этих заказах"""
    if not order_ids: return set()
    ph=','.join('?'*len(order_ids))
    participants=set()
    for row in conn.execute(f"SELECT DISTINCT maker_id FROM elements WHERE order_id IN ({ph}) AND maker_id IS NOT NULL",order_ids).fetchall():
        participants.add(row['maker_id'])
    for row in conn.execute(f"SELECT DISTINCT installer_id FROM elements WHERE order_id IN ({ph}) AND installer_id IS NOT NULL",order_ids).fetchall():
        participants.add(row['installer_id'])
    for row in conn.execute(f"SELECT DISTINCT measurer_id FROM elements WHERE order_id IN ({ph}) AND measurer_id IS NOT NULL",order_ids).fetchall():
        participants.add(row['measurer_id'])
    for row in conn.execute(f"SELECT DISTINCT eh.employee_id FROM element_helpers eh JOIN elements el ON eh.element_id=el.id WHERE el.order_id IN ({ph})",order_ids).fetchall():
        participants.add(row['employee_id'])
    return participants

def calc_month_salary(month, year):
    conn=get_db(); S=get_settings()
    emps=conn.execute("SELECT * FROM employees WHERE status='активен' ORDER BY name").fetchall()
    ready=conn.execute('''SELECT id FROM orders WHERE status IN ("Монтаж сделан","Закрыт")
        AND strftime("%Y",COALESCE(montage_done_at,closed_at))=?
        AND strftime("%m",COALESCE(montage_done_at,closed_at))=?''',
        (str(year),f'{month:02d}')).fetchall()
    oids=[o['id'] for o in ready]
    total_margin=0
    if oids:
        ph=','.join('?'*len(oids))
        for o in conn.execute(f'''SELECT
            COALESCE((SELECT SUM(amount) FROM order_payments WHERE order_id=o.id),0) as rev,
            COALESCE((SELECT SUM(cost) FROM order_materials WHERE order_id=o.id),0) as mat,
            COALESCE((SELECT SUM(zp_maker+zp_installer+zp_helpers+zp_extra) FROM elements WHERE order_id=o.id),0) as zp,
            COALESCE((SELECT SUM(qty*price) FROM consumables WHERE order_id=o.id),0) as cons,
            COALESCE((SELECT SUM(amount) FROM order_extras WHERE order_id=o.id),0) as extras,
            COALESCE(o.transport_cost,0) as transport,
            COALESCE(o.delivery_cost,0) as delivery
            FROM orders o WHERE o.id IN ({ph})''',oids).fetchall():
            total_margin+=max(0,(o['rev'] or 0)-(o['mat'] or 0)-(o['zp'] or 0)-(o['cons'] or 0)-(o['extras'] or 0)-(o['transport'] or 0)-(o['delivery'] or 0))
    penalties=conn.execute('''SELECT p.*,e.name as employee_name FROM penalties p
        LEFT JOIN employees e ON p.employee_id=e.id
        WHERE p.pen_month=? AND p.pen_year=?''',(month,year)).fetchall()
    pen_pct=sum(p['pct'] for p in penalties)/100
    bonus_fund_raw=total_margin*S.get('bonus_pct',0.05)
    bonus_fund=bonus_fund_raw*max(0,1-pen_pct)

    # Формула бонуса: 30% мастер, 30% поровну участникам, 40% по заработку
    master_share=S.get('master_bonus_share',0.30)
    equal_share=S.get('equal_bonus_share',0.30)
    prop_share=S.get('prop_bonus_share',0.40)

    master_bonus_pool=round(bonus_fund*master_share)
    equal_bonus_pool=bonus_fund*equal_share
    prop_bonus_pool=bonus_fund*prop_share

    # Участники заказов этого месяца
    participants=get_order_participants(conn,oids)

    emp_raw={}
    for emp in emps:
        eid=emp['id']; zm=zu=zh=ze=zmeas=0
        if oids:
            ph=','.join('?'*len(oids))
            zm=conn.execute(f"SELECT COALESCE(SUM(zp_maker),0) as s FROM elements WHERE order_id IN ({ph}) AND maker_id=?",oids+[eid]).fetchone()['s'] or 0
            zu=conn.execute(f"SELECT COALESCE(SUM(zp_installer),0) as s FROM elements WHERE order_id IN ({ph}) AND installer_id=?",oids+[eid]).fetchone()['s'] or 0
            for el in conn.execute(f"SELECT id,zp_helpers FROM elements WHERE order_id IN ({ph})",oids).fetchall():
                hids=[h['employee_id'] for h in conn.execute("SELECT employee_id FROM element_helpers WHERE element_id=?",(el['id'],)).fetchall()]
                if eid in hids and len(hids)>0: zh+=(el['zp_helpers'] or 0)/len(hids)
            ze=conn.execute(f"SELECT COALESCE(SUM(zp_extra),0) as s FROM elements WHERE order_id IN ({ph}) AND maker_id=?",oids+[eid]).fetchone()['s'] or 0
            zmeas=conn.execute(f"SELECT COALESCE(SUM(COALESCE(zp_measurer,0)),0) as s FROM elements WHERE order_id IN ({ph}) AND measurer_id=?",oids+[eid]).fetchone()['s'] or 0
        # Доплаты по заказам (order_extras)
        zextra=0
        if oids:
            ph2=','.join('?'*len(oids))
            zextra=conn.execute(f"SELECT COALESCE(SUM(amount),0) as s FROM order_extras WHERE order_id IN ({ph2}) AND employee_id=?",oids+[eid]).fetchone()['s'] or 0
        sdelnie=round(zm+zu+zh+ze+zmeas+zextra)
        is_helper = emp['role'] and 'помощник' in emp['role'].lower()
        emp_raw[eid]={'emp':emp,'zm':round(zm),'zu':round(zu),'zh':round(zh),'ze':round(ze),'zextra':round(zextra),
                      'zmeas':round(zmeas),'sdelnie':sdelnie,'base':emp['base_salary'] or 0,
                      'is_participant': eid in participants, 'is_helper': is_helper}

    # 30% мастер (оклад+сдельный)
    masters=[d for d in emp_raw.values() if d['emp']['salary_type']=='оклад+сдельный']

    # 30% поровну участникам (НЕ помощники)
    equal_participants=[d for d in emp_raw.values() if d['is_participant'] and not d['is_helper'] and d['emp']['salary_type']!='оклад+сдельный']
    equal_per_person=round(equal_bonus_pool/len(equal_participants)) if equal_participants else 0

    # 40% пропорционально заработку (НЕ помощники, НЕ мастер)
    prop_workers=[d for d in emp_raw.values() if not d['is_helper'] and d['emp']['salary_type']!='оклад+сдельный']
    total_sdelnie=sum(d['sdelnie'] for d in prop_workers)

    result=[]
    for eid,d in emp_raw.items():
        emp=d['emp']
        # Бонус
        if emp['salary_type']=='оклад+сдельный':
            bonus=master_bonus_pool
        elif d['is_helper']:
            bonus=0  # помощники не получают бонус
        else:
            eq=equal_per_person if d['is_participant'] else 0
            prop=round(prop_bonus_pool*d['sdelnie']/total_sdelnie) if total_sdelnie>0 else 0
            bonus=eq+prop

        pays=conn.execute('''SELECT pay_type,SUM(amount) as s FROM payments
            WHERE employee_id=? AND strftime("%Y",pay_date)=? AND strftime("%m",pay_date)=?
            GROUP BY pay_type''',(eid,str(year),f'{month:02d}')).fetchall()
        paid_adv=sum(p['s'] for p in pays if p['pay_type']=='аванс')
        paid_main=sum(p['s'] for p in pays if p['pay_type']=='основная')
        paid_bonus=sum(p['s'] for p in pays if p['pay_type']=='бонус')
        # Сдельная ЗП (без бонуса)
        salary_total=d['base']+d['sdelnie']
        salary_to_pay=round(salary_total-paid_adv-paid_main)
        result.append({**d,'bonus':round(bonus),
                       'salary_total':round(salary_total),
                       'total':round(salary_total+bonus),
                       'zextra':round(d.get('zextra',0) or 0),
                       'paid_adv':round(paid_adv),'paid_main':round(paid_main),
                       'paid_bonus':round(paid_bonus),
                       'salary_to_pay':salary_to_pay,
                       'bonus_to_pay':round(bonus-paid_bonus),
                       'to_pay':round(salary_total+bonus-paid_adv-paid_main-paid_bonus)})
    # Список выплат за месяц (для редактирования)
    all_pays=conn.execute('''SELECT p.*,e.name as emp_name FROM payments p
        JOIN employees e ON p.employee_id=e.id
        WHERE strftime("%Y",p.pay_date)=? AND strftime("%m",p.pay_date)=?
        ORDER BY p.pay_date DESC''',(str(year),f'{month:02d}')).fetchall()
    conn.close()
    return result,round(bonus_fund),round(total_margin),penalties,all_pays

@app.route('/salary')
@login_required
def salary():
    now=datetime.now()
    month=int(request.args.get('month',now.month)); year=int(request.args.get('year',now.year))
    result,bonus_fund,total_margin,penalties,all_pays=calc_month_salary(month,year)
    conn=get_db(); emps=conn.execute("SELECT * FROM employees WHERE status='активен' ORDER BY name").fetchall()
    # Годовые итоги
    year_totals={}
    for m in range(1,13):
        res,_,_,_,_=calc_month_salary(m,year)
        for r in res:
            n=r['emp']['name']; year_totals.setdefault(n,0); year_totals[n]+=r['total']
    conn.close()
    return render_template('salary.html',result=result,month=month,year=year,
        months=MONTHS,month_name=MONTHS[month-1],bonus_fund=bonus_fund,
        total_margin=total_margin,penalties=penalties,employees=emps,
        today=date.today().strftime('%Y-%m-%d'),year_totals=year_totals,all_pays=all_pays)

@app.route('/salary/pay',methods=['POST'])
@login_required
def salary_pay():
    f=request.form; conn=get_db()
    conn.execute("INSERT INTO payments(employee_id,pay_date,pay_type,amount,comment) VALUES(?,?,?,?,?)",
        (int(f['employee_id']),f['pay_date'],f['pay_type'],float(f.get('amount') or 0),f.get('comment','')))
    conn.commit(); conn.close()
    return redirect(f'/salary?month={f.get("month")}&year={f.get("year")}')

@app.route('/salary/pay/<int:pid>/edit',methods=['POST'])
@login_required
def salary_pay_edit(pid):
    f=request.form; conn=get_db()
    conn.execute("UPDATE payments SET pay_date=?,pay_type=?,amount=?,comment=? WHERE id=?",
        (f['pay_date'],f['pay_type'],float(f.get('amount') or 0),f.get('comment',''),pid))
    conn.commit(); conn.close()
    return redirect(f'/salary?month={f.get("month")}&year={f.get("year")}')

@app.route('/salary/pay/<int:pid>/delete',methods=['POST'])
@login_required
def salary_pay_delete(pid):
    f=request.form; conn=get_db()
    conn.execute("DELETE FROM payments WHERE id=?",(pid,))
    conn.commit(); conn.close()
    return redirect(f'/salary?month={f.get("month")}&year={f.get("year")}')

@app.route('/salary/pay/<int:pid>/edit_from_worker',methods=['POST'])
@login_required
def salary_pay_edit_worker(pid):
    f=request.form; conn=get_db()
    pay=conn.execute("SELECT p.*,e.name FROM payments p JOIN employees e ON p.employee_id=e.id WHERE p.id=?",(pid,)).fetchone()
    conn.execute("UPDATE payments SET pay_date=?,pay_type=?,amount=?,comment=? WHERE id=?",
        (f['pay_date'],f['pay_type'],float(f.get('amount') or 0),f.get('comment',''),pid))
    conn.commit()
    emp_name=pay['name']
    conn.close()
    return redirect(f'/worker/{emp_name}?month={f.get("month","")}&year={f.get("year","")}')

@app.route('/salary/pay/<int:pid>/delete_from_worker',methods=['POST'])
@login_required
def salary_pay_delete_worker(pid):
    f=request.form; conn=get_db()
    pay=conn.execute("SELECT p.*,e.name FROM payments p JOIN employees e ON p.employee_id=e.id WHERE p.id=?",(pid,)).fetchone()
    emp_name=pay['name']
    conn.execute("DELETE FROM payments WHERE id=?",(pid,))
    conn.commit(); conn.close()
    return redirect(f'/worker/{emp_name}?month={f.get("month","")}&year={f.get("year","")}')

@app.route('/salary/penalty/add',methods=['POST'])
@login_required
def penalty_add():
    f=request.form; conn=get_db()
    conn.execute("INSERT INTO penalties(pen_month,pen_year,reason,pct,employee_id,comment,created_date) VALUES(?,?,?,?,?,?,?)",
        (int(f['month']),int(f['year']),f['reason'],float(f.get('pct') or 10),
         int(f['employee_id']) if f.get('employee_id') else None,
         f.get('comment',''),date.today().strftime('%Y-%m-%d')))
    conn.commit(); conn.close()
    return redirect(f'/salary?month={f.get("month")}&year={f.get("year")}')

@app.route('/salary/penalty/<int:pid>/delete',methods=['POST'])
@login_required
def penalty_delete(pid):
    f=request.form; conn=get_db()
    conn.execute("DELETE FROM penalties WHERE id=?",(pid,))
    conn.commit(); conn.close()
    return redirect(f'/salary?month={f.get("month")}&year={f.get("year")}')

# ── СТРАНИЦА РАБОТНИКА ────────────────────────────────────────
@app.route('/worker/<name>')
def worker_view(name):
    now=datetime.now()
    month=int(request.args.get('month',now.month)); year=int(request.args.get('year',now.year))
    conn=get_db(); emp=conn.execute("SELECT * FROM employees WHERE name=?",(name,)).fetchone()
    if not emp: conn.close(); return f'<h2>Сотрудник {name} не найден</h2>'
    history=conn.execute("SELECT * FROM payments WHERE employee_id=? ORDER BY pay_date DESC LIMIT 30",(emp['id'],)).fetchall()
    eid=emp['id']
    my_elements=conn.execute('''SELECT el.*,o.number,o.client,o.montage_done_at,o.closed_at,o.status,
        em.name as maker_name
        FROM elements el
        JOIN orders o ON el.order_id=o.id
        LEFT JOIN employees em ON el.maker_id=em.id
        WHERE o.status IN ("Монтаж сделан","Закрыт")
        AND strftime("%Y",COALESCE(o.montage_done_at,o.closed_at))=?
        AND strftime("%m",COALESCE(o.montage_done_at,o.closed_at))=?
        AND (el.maker_id=? OR el.installer_id=? OR el.measurer_id=?)
        ORDER BY COALESCE(o.montage_done_at,o.closed_at)''',
        (str(year),f'{month:02d}',eid,eid,eid)).fetchall()
    # Также элементы где как помощник
    helper_els=conn.execute('''SELECT el.*,o.number,o.client,o.montage_done_at,o.closed_at
        FROM element_helpers eh
        JOIN elements el ON eh.element_id=el.id
        JOIN orders o ON el.order_id=o.id
        WHERE eh.employee_id=?
        AND o.status IN ("Монтаж сделан","Закрыт")
        AND strftime("%Y",COALESCE(o.montage_done_at,o.closed_at))=?
        AND strftime("%m",COALESCE(o.montage_done_at,o.closed_at))=?''',
        (eid,str(year),f'{month:02d}')).fetchall()
    # Доплаты работника за этот месяц
    my_extras=conn.execute("""SELECT oe.*,o.number,o.client FROM order_extras oe
        JOIN orders o ON oe.order_id=o.id
        WHERE oe.employee_id=?
        AND o.status IN ('Монтаж сделан','Закрыт')
        AND strftime('%Y',COALESCE(o.montage_done_at,o.closed_at))=?
        AND strftime('%m',COALESCE(o.montage_done_at,o.closed_at))=?
        ORDER BY oe.id""",(eid,str(year),f'{month:02d}')).fetchall()
    conn.close()
    result,bonus_fund,total_margin,penalties,all_pays=calc_month_salary(month,year)
    my_data=next((r for r in result if r['emp']['id']==eid),None)
    # Годовые итоги
    yearly=[]
    year_total=0
    for m in range(1,13):
        res,_,_,_,_=calc_month_salary(m,year)
        my=next((r for r in res if r['emp']['id']==eid),None)
        if my:
            yearly.append({'month':MONTHS[m-1],'total':my['total'],'to_pay':my['to_pay'],'sdelnie':my['sdelnie']})
            year_total+=my['total']
    return render_template('worker_view.html',emp=emp,data=my_data,month=month,year=year,
        months=MONTHS,month_name=MONTHS[month-1],history=history,
        my_elements=my_elements,helper_els=helper_els,my_extras=my_extras,
        penalties=penalties,yearly=yearly,year_total=year_total,eid=eid,
        is_owner=session.get('logged_in',False))

# ── ПАНЕЛЬ МАСТЕРА ────────────────────────────────────────────
MASTER_PASSWORD = 'master2026'

@app.route('/master/login', methods=['GET','POST'])
def master_login():
    if request.method=='POST':
        if request.form.get('password')==MASTER_PASSWORD:
            session['master_logged_in']=True
            return redirect('/master')
        return render_template('login.html',error='Неверный пароль')
    return render_template('login.html',error=None)

def master_required(f):
    @wraps(f)
    def d(*a,**kw):
        if not session.get('master_logged_in'): return redirect('/master/login')
        return f(*a,**kw)
    return d

@app.route('/master')
@master_required
def master_dashboard():
    now=datetime.now()
    month=int(request.args.get('month',now.month)); year=int(request.args.get('year',now.year))
    conn=get_db()
    # Заказы (без цен и маржи)
    orders=conn.execute('''SELECT o.id,o.number,o.created_date,o.agreed_date,o.montage_date,
        o.client,o.address,o.status,o.comment
        FROM orders o WHERE o.status NOT IN ('Отменён')
        ORDER BY o.created_date DESC''').fetchall()
    # Зарплата
    result,bonus_fund,total_margin,penalties,all_pays=calc_month_salary(month,year)
    emps=conn.execute("SELECT * FROM employees WHERE status='активен' ORDER BY name").fetchall()
    conn.close()
    return render_template('master_dashboard.html',orders=orders,
        result=result,month=month,year=year,months=MONTHS,month_name=MONTHS[month-1],
        bonus_fund=bonus_fund,penalties=penalties,employees=emps,
        today=date.today().strftime('%Y-%m-%d'))

@app.route('/master/order/<int:oid>')
@master_required
def master_order_detail(oid):
    conn=get_db()
    order=conn.execute("SELECT id,number,created_date,agreed_date,montage_date,client,phone,address,status,comment FROM orders WHERE id=?",(oid,)).fetchone()
    if not order: conn.close(); return redirect('/master')
    elements=conn.execute('''SELECT el.*,em.name as maker_name,ei.name as installer_name,ez.name as measurer_name
        FROM elements el LEFT JOIN employees em ON el.maker_id=em.id
        LEFT JOIN employees ei ON el.installer_id=ei.id
        LEFT JOIN employees ez ON el.measurer_id=ez.id
        WHERE el.order_id=? ORDER BY el.id''',(oid,)).fetchall()
    hmap={}
    for el in elements:
        hmap[el['id']]=[h['name'] for h in conn.execute(
            'SELECT e.name FROM element_helpers eh JOIN employees e ON eh.employee_id=e.id WHERE eh.element_id=?',
            (el['id'],)).fetchall()]
    extras=conn.execute('''SELECT oe.*,e.name as emp_name FROM order_extras oe
        JOIN employees e ON oe.employee_id=e.id WHERE oe.order_id=? ORDER BY oe.id''',(oid,)).fetchall()
    total_zp=sum((e['zp_maker'] or 0)+(e['zp_installer'] or 0)+(e['zp_helpers'] or 0)+(e['zp_extra'] or 0)+(e['zp_measurer'] or 0) for e in elements)
    total_extras=sum(ex['amount'] or 0 for ex in extras)
    order_mats=conn.execute("SELECT article,material_type,slab_type,bought_qty FROM order_materials WHERE order_id=?",(oid,)).fetchall()
    conn.close()
    return render_template('master_order.html',order=order,elements=elements,hmap=hmap,
        extras=extras,total_zp=total_zp,total_extras=total_extras,order_mats=order_mats)

@app.route('/master/logout')
def master_logout():
    session.pop('master_logged_in',None)
    return redirect('/master/login')

# ── МАТЕРИАЛЫ СКЛАД ──────────────────────────────────────────
@app.route('/materials')
@login_required
def materials():
    conn=get_db()
    q=request.args.get('q','').strip()
    mtype=request.args.get('type','')  # приход/расход
    where_clause='1=1'; params=[]
    if q:
        where_clause+=" AND LOWER(m.article) LIKE LOWER(?)"
        params.append(f'%{q}%')
    if mtype:
        where_clause+=" AND m.move_type=?"
        params.append(mtype)
    moves=conn.execute(f"SELECT m.*,o.number as order_num FROM materials m LEFT JOIN orders o ON m.order_id=o.id WHERE {where_clause} ORDER BY m.move_date DESC,m.id DESC",params).fetchall()
    # Summary with same filter
    sum_where='1=1'; sum_params=[]
    if q:
        sum_where+=" AND LOWER(article) LIKE LOWER(?)"
        sum_params.append(f'%{q}%')
    summary=conn.execute(f'''SELECT article,
        SUM(CASE WHEN move_type="приход" THEN sheets_full ELSE 0 END) as inc_f,
        SUM(CASE WHEN move_type="приход" THEN sheets_mm ELSE 0 END) as inc_mm,
        SUM(CASE WHEN move_type="расход" THEN sheets_full ELSE 0 END) as exp_f,
        SUM(CASE WHEN move_type="расход" THEN sheets_mm ELSE 0 END) as exp_mm,
        SUM(CASE WHEN move_type="приход" THEN (sheets_full*3680+sheets_mm)*price_per_sheet/3680.0 ELSE 0 END) as cost
        FROM materials WHERE {sum_where} GROUP BY article ORDER BY article''',sum_params).fetchall()
    conn.close()
    return render_template('materials.html',moves=moves,summary=summary,
        today=date.today().strftime('%Y-%m-%d'),search=q,type_f=mtype)

@app.route('/materials/add',methods=['POST'])
@login_required
def material_add():
    f=request.form; conn=get_db()
    conn.execute("INSERT INTO materials(article,move_date,move_type,sheets_full,sheets_mm,price_per_sheet,supplier,comment) VALUES(?,?,?,?,?,?,?,?)",
        (f.get('article','').upper().strip(),f['move_date'],f['move_type'],
         int(f.get('sheets_full') or 0),int(f.get('sheets_mm') or 0),
         float(f.get('price_per_sheet') or 0),f.get('supplier',''),f.get('comment','')))
    conn.commit(); conn.close(); return redirect('/materials')

@app.route('/materials/<int:mid>/delete',methods=['POST'])
@login_required
def material_delete(mid):
    conn=get_db(); conn.execute("DELETE FROM materials WHERE id=?",(mid,))
    conn.commit(); conn.close(); return redirect('/materials')

# ── ОТЧЁТ ────────────────────────────────────────────────────
@app.route('/report')
@login_required
def report():
    now=datetime.now()
    month=int(request.args.get('month',now.month)); year=int(request.args.get('year',now.year))
    conn=get_db()
    def stats(where,p):
        ids=[r['id'] for r in conn.execute(f'SELECT id FROM orders WHERE {where}',p).fetchall()]
        if not ids: return {'count':0,'revenue':0,'mat':0,'zp':0,'cons':0,'extras':0,'margin':0}
        rev=mat=zp=cons=transport=delivery=extras=0
        for oid in ids:
            rev+=conn.execute("SELECT COALESCE(SUM(amount),0) as s FROM order_payments WHERE order_id=?",(oid,)).fetchone()['s'] or 0
            mat+=conn.execute("SELECT COALESCE(SUM(cost),0) as s FROM order_materials WHERE order_id=?",(oid,)).fetchone()['s'] or 0
            zp+=conn.execute("SELECT COALESCE(SUM(zp_maker+zp_installer+zp_helpers+zp_extra+COALESCE(zp_measurer,0)),0) as s FROM elements WHERE order_id=?",(oid,)).fetchone()['s'] or 0
            cons+=conn.execute("SELECT COALESCE(SUM(qty*price),0) as s FROM consumables WHERE order_id=?",(oid,)).fetchone()['s'] or 0
            transport+=conn.execute("SELECT COALESCE(transport_cost,0) as s FROM orders WHERE id=?",(oid,)).fetchone()['s'] or 0
            delivery+=conn.execute("SELECT COALESCE(delivery_cost,0) as s FROM orders WHERE id=?",(oid,)).fetchone()['s'] or 0
            extras+=conn.execute("SELECT COALESCE(SUM(amount),0) as s FROM order_extras WHERE order_id=?",(oid,)).fetchone()['s'] or 0
        return {'count':len(ids),'revenue':rev,'mat':mat,'zp':zp,'cons':cons,'extras':extras,'margin':rev-mat-zp-cons-transport-delivery-extras}
    cond='status IN ("Монтаж сделан","Закрыт")'
    dt='COALESCE(montage_done_at,closed_at)'
    all_s=stats(cond,[])
    yr_s=stats(f'{cond} AND strftime("%Y",{dt})=?',[str(year)])
    mn_s=stats(f'{cond} AND strftime("%Y",{dt})=? AND strftime("%m",{dt})=?',[str(year),f'{month:02d}'])
    today=date.today().strftime('%Y-%m-%d')
    active=conn.execute('''SELECT id,number,client,agreed_date,status,price_total,
        COALESCE((SELECT SUM(amount) FROM order_payments WHERE order_id=o.id),0) as paid
        FROM orders o WHERE status NOT IN ("Закрыт","Отменён") ORDER BY agreed_date''').fetchall()
    overdue=[d for d in active if d['agreed_date'] and d['agreed_date']<today]
    conn.close()
    in_work=len([d for d in active if d['status'] not in ('Закрыт','Отменён')])
    return render_template('report.html',all=all_s,year=yr_s,month=mn_s,
        active=active,overdue=overdue,in_work=in_work,
        sel_month=month,sel_year=year,months=MONTHS,month_name=MONTHS[month-1])

# ── СОТРУДНИКИ ───────────────────────────────────────────────
@app.route('/employees')
@login_required
def employees():
    conn=get_db(); emps=conn.execute("SELECT * FROM employees ORDER BY status DESC,name").fetchall(); conn.close()
    return render_template('employees.html',employees=emps)

@app.route('/employees/add',methods=['POST'])
@login_required
def employee_add():
    f=request.form; conn=get_db()
    conn.execute("INSERT INTO employees(name,role,phone,salary_type,base_salary) VALUES(?,?,?,?,?)",
        (f['name'],f.get('role',''),f.get('phone',''),f.get('salary_type','сдельный'),float(f.get('base_salary') or 0)))
    conn.commit(); conn.close(); return redirect('/employees')

@app.route('/employees/<int:eid>/edit',methods=['POST'])
@login_required
def employee_edit(eid):
    f=request.form; conn=get_db()
    conn.execute("UPDATE employees SET name=?,role=?,phone=?,salary_type=?,base_salary=? WHERE id=?",
        (f['name'],f.get('role',''),f.get('phone',''),f.get('salary_type','сдельный'),float(f.get('base_salary') or 0),eid))
    conn.commit(); conn.close(); return redirect('/employees')

@app.route('/employees/<int:eid>/toggle',methods=['POST'])
@login_required
def employee_toggle(eid):
    conn=get_db(); emp=conn.execute("SELECT status FROM employees WHERE id=?",(eid,)).fetchone()
    conn.execute("UPDATE employees SET status=? WHERE id=?",('архив' if emp['status']=='активен' else 'активен',eid))
    conn.commit(); conn.close(); return redirect('/employees')

# ── СПРАВОЧНИК КАМНЯ ──────────────────────────────────────────
@app.route('/stone_brands')
@login_required
def stone_brands_page():
    conn=get_db()
    brands=conn.execute("SELECT * FROM stone_brands ORDER BY material_type,name").fetchall()
    articles=conn.execute("SELECT sa.*,sb.name as brand_name,sb.material_type FROM stone_articles sa LEFT JOIN stone_brands sb ON sa.brand_id=sb.id ORDER BY sa.article").fetchall()
    conn.close()
    return render_template('stone_brands.html',brands=brands,articles=articles)

@app.route('/stone_brands/add',methods=['POST'])
@login_required
def stone_brand_add():
    f=request.form; conn=get_db()
    conn.execute("INSERT OR IGNORE INTO stone_brands(material_type,name) VALUES(?,?)",
        (f.get('material_type','акрил'),f.get('name','').upper().strip()))
    conn.commit(); conn.close()
    return redirect('/stone_brands')

@app.route('/stone_brands/<int:bid>/delete',methods=['POST'])
@login_required
def stone_brand_delete(bid):
    conn=get_db()
    conn.execute("DELETE FROM stone_articles WHERE brand_id=?",(bid,))
    conn.execute("DELETE FROM stone_brands WHERE id=?",(bid,))
    conn.commit(); conn.close()
    return redirect('/stone_brands')

@app.route('/stone_articles/add',methods=['POST'])
@login_required
def stone_article_add():
    f=request.form; conn=get_db()
    conn.execute("INSERT OR IGNORE INTO stone_articles(brand_id,article) VALUES(?,?)",
        (int(f['brand_id']) if f.get('brand_id') else None,f.get('article','').upper().strip()))
    conn.commit(); conn.close()
    return redirect('/stone_brands')

@app.route('/stone_articles/<int:aid>/delete',methods=['POST'])
@login_required
def stone_article_delete(aid):
    conn=get_db()
    conn.execute("DELETE FROM stone_articles WHERE id=?",(aid,))
    conn.commit(); conn.close()
    return redirect('/stone_brands')

@app.route('/api/brands/<material_type>')
def api_brands(material_type):
    """JSON API для динамической загрузки брендов по типу материала"""
    conn=get_db()
    brands=conn.execute("SELECT id,name FROM stone_brands WHERE material_type=? ORDER BY name",(material_type,)).fetchall()
    articles=conn.execute("SELECT sa.article,sb.name as brand FROM stone_articles sa JOIN stone_brands sb ON sa.brand_id=sb.id WHERE sb.material_type=? ORDER BY sa.article",(material_type,)).fetchall()
    conn.close()
    import json
    return json.dumps({'brands':[dict(b) for b in brands],'articles':[dict(a) for a in articles]},ensure_ascii=False), 200, {'Content-Type':'application/json'}

# ── НАСТРОЙКИ ────────────────────────────────────────────────
@app.route('/settings',methods=['GET','POST'])
@login_required
def settings_view():
    conn=get_db()
    if request.method=='POST':
        for k,v in request.form.items():
            try: conn.execute("UPDATE settings SET value=? WHERE key=?",(float(v),k))
            except: pass
        conn.commit(); conn.close(); return redirect('/settings')
    settings=conn.execute("SELECT * FROM settings ORDER BY key").fetchall(); conn.close()
    labels={
        'acrylic_sheet_area':'Площадь листа акрила (м²)',
        'acrylic_table_maker':'Акрил: столешница/остров/барная стойка (₽/лист)',
        'acrylic_window_maker':'Акрил: подоконник/стеновая панель (₽/лист)',
        'acrylic_sink_std':'Акрил: мойка стандарт (₽)',
        'acrylic_sink_vega':'Акрил: мойка вега (₽)',
        'acrylic_sink_hard':'Акрил: мойка сложная/щелевая (₽)',
        'acrylic_board':'Акрил: доска (₽/шт)',
        'acrylic_restore':'Акрил: реставрация (₽/лист)',
        'acrylic_installer':'Акрил: установщик (₽/лист)',
        'acrylic_helpers_pool':'Акрил: помощники пул (₽/лист)',
        'quartz_maker_m2':'Кварц: изготовитель (₽/м²)',
        'quartz_inst_1h':'Кварц: установщик 1 пом (₽/м²)',
        'quartz_help_1h':'Кварц: помощник 1 (₽/м²)',
        'quartz_inst_2h':'Кварц: установщик 2 пом (₽/м²)',
        'quartz_help_2h':'Кварц: помощник 2 (₽/м²)',
        'quartz_inst_3h':'Кварц: установщик 3+ пом (₽/м²)',
        'quartz_help_3h':'Кварц: помощник 3+ (₽/м²)',
        'extra_radius':'Доплата: радиус (₽/шт, изготовителю)',
        'extra_bevel1':'Доплата: фаска 1 (₽/м.п.)',
        'extra_bevel2':'Доплата: фаска 2 (₽/м.п.)',
        'extra_groove':'Доплата: проточка (₽/шт)',
        'extra_gloss':'Доплата: глянец (₽/м.п.)',
        'measurer_fee':'Замер штатный (₽/выезд)',
        'bonus_pct':'Бонусный фонд — % от маржи (0.05=5%)',
        'master_bonus_share':'Мастер — доля бонуса (0.30=30%)',
        'equal_bonus_share':'Поровну участникам — доля (0.30=30%)',
        'prop_bonus_share':'Пропорционально заработку — доля (0.40=40%)',
        'transport_per_km':'Транспорт (₽/км)',
    }
    mail_configured=bool(MAIL_TO and MAIL_FROM and MAIL_PASS)
    # Split into rate settings (numeric) for display
    rate_settings = [s for s in settings if s['key'] in labels]
    email_settings = []  # email via env vars, not DB
    email_labels = {
        'email_from': 'Email отправителя (MAIL_FROM в Railway Variables)',
        'email_to': 'Email получателя (MAIL_TO в Railway Variables)',
        'email_password': 'Пароль приложения Gmail (MAIL_PASS в Railway Variables)',
    }
    # Add combined labels
    all_labels = {**labels, **email_labels}
    return render_template('settings.html',settings=settings,labels=all_labels,
        rate_settings=rate_settings, email_settings=email_settings,
        mail_configured=mail_configured,mail_to=MAIL_TO)

@app.route('/backup')
@login_required
def backup():
    return send_file(DB,as_attachment=True,download_name=f'smartakril_{date.today().strftime("%Y%m%d")}.db')

@app.route('/backup/email',methods=['POST'])
@login_required
def backup_email_now():
    ok=send_backup_email()
    if ok: flash('✅ Резервная копия отправлена на email','success')
    else: flash('❌ Ошибка. Проверьте MAIL_TO, MAIL_FROM, MAIL_PASS в Railway Variables','error')
    return redirect('/settings')

@app.route('/orders/<int:oid>/print')
@login_required
def order_print(oid):
    conn=get_db(); order=conn.execute("SELECT * FROM orders WHERE id=?",(oid,)).fetchone()
    elements=conn.execute('''SELECT el.*,em.name as maker_name FROM elements el
        LEFT JOIN employees em ON el.maker_id=em.id WHERE el.order_id=? ORDER BY el.id''',(oid,)).fetchall()
    hmap={el['id']:[h['name'] for h in conn.execute('SELECT e.name FROM element_helpers eh JOIN employees e ON eh.employee_id=e.id WHERE eh.element_id=?',(el['id'],)).fetchall()] for el in elements}
    order_mats=conn.execute("SELECT * FROM order_materials WHERE order_id=?",(oid,)).fetchall()
    opays=conn.execute("SELECT * FROM order_payments WHERE order_id=? ORDER BY pay_date",(oid,)).fetchall()
    consumables=conn.execute("SELECT * FROM consumables WHERE order_id=?",(oid,)).fetchall()
    extras=conn.execute('''SELECT oe.*,e.name as emp_name FROM order_extras oe
        JOIN employees e ON oe.employee_id=e.id WHERE oe.order_id=? ORDER BY oe.id''',(oid,)).fetchall()
    total_price=order['price_total'] or 0
    total_paid=sum(p['amount'] or 0 for p in opays)
    conn.close()
    return render_template('order_print.html',order=order,elements=elements,hmap=hmap,
        order_mats=order_mats,opays=opays,consumables=consumables,extras=extras,
        total_price=total_price,total_paid=total_paid,
        today=date.today().strftime('%d.%m.%Y'))


@app.route('/orders/<int:oid>/share')
def order_share(oid):
    """Публичная страница заказа для работников — без денег"""
    conn=get_db(); order=conn.execute("SELECT * FROM orders WHERE id=?",(oid,)).fetchone()
    if not order: conn.close(); return '<h2>Заказ не найден</h2>'
    elements=conn.execute('''SELECT el.*,em.name as maker_name,ei.name as installer_name,ez.name as measurer_name
        FROM elements el LEFT JOIN employees em ON el.maker_id=em.id
        LEFT JOIN employees ei ON el.installer_id=ei.id
        LEFT JOIN employees ez ON el.measurer_id=ez.id
        WHERE el.order_id=? ORDER BY el.id''',(oid,)).fetchall()
    hmap={}
    for el in elements:
        hmap[el['id']]=[h['name'] for h in conn.execute(
            'SELECT e.name FROM element_helpers eh JOIN employees e ON eh.employee_id=e.id WHERE eh.element_id=?',
            (el['id'],)).fetchall()]
    order_mats=conn.execute("SELECT article,material_type,slab_type,bought_qty FROM order_materials WHERE order_id=?",(oid,)).fetchall()
    conn.close()
    return render_template('order_share.html',order=order,elements=elements,hmap=hmap,order_mats=order_mats)

@app.route('/help')
@app.route('/guide')
@login_required
def help_page():
    return render_template('help.html')

@app.route('/instructions')
@login_required
def instructions():
    return render_template('instructions.html')


def _seed_demo_data():
    """Загружает демо-данные в пустую базу"""
    conn = get_db()
    if conn.execute("SELECT COUNT(*) as c FROM orders").fetchone()['c'] > 0:
        conn.close()
        return False
    today = date.today()
    def d(n): return (today - timedelta(days=n)).strftime('%Y-%m-%d')
    orders = [
        ('К-001', d(45), 'Смирнова Анна', '+7 917 123 4567', 'ул.Баумана 45', 'Монтаж сделан', 85000, d(3), 'Кухня акрил + мойка'),
        ('К-002', d(38), 'Петров Игорь', '+7 917 234 5678', 'пр.Победы 10', 'Закрыт', 120000, d(2), 'Кухня кварц + акрил'),
        ('К-003', d(30), 'Козлова Мария', '+7 917 345 6789', 'ул.Чехова 8', 'Монтаж сделан', 65000, d(1), 'Подоконники 4 шт'),
        ('К-004', d(20), 'Новиков Алексей', '+7 917 456 7890', 'ул.Ленина 120', 'В работе', 95000, None, 'Кухня + барная стойка'),
        ('К-005', d(10), 'Морозова Елена', '+7 917 567 8901', 'ул.Горького 3', 'В работе', 145000, None, 'Большая кухня кварц + мойка'),
    ]
    for num,cdate,client,phone,addr,status,price,mdate,comment in orders:
        closed = mdate if status=='Закрыт' else None
        conn.execute("INSERT INTO orders(number,created_date,agreed_date,client,phone,address,status,price_total,montage_done_at,closed_at,comment) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
            (num,cdate,d(int((today-date.fromisoformat(cdate)).days)-10),client,phone,addr,status,price,mdate,closed,comment))
    conn.commit()
    oids=[r['id'] for r in conn.execute("SELECT id FROM orders ORDER BY id").fetchall()]
    for oid,art,mtype,slab,qty,cost in [
        (oids[0],'SSA340','акрил','акрил 3680×760',1.5,27000),
        (oids[1],'IQ5001','кварц','Jumbo 3300×1650',1.0,68000),
        (oids[1],'SSA185','акрил','акрил 3680×760',0.5,9000),
        (oids[2],'SSA220','акрил','акрил 3680×760',2.0,36000),
        (oids[3],'IQ3010','кварц','Jumbo 3200×1600',1.5,82000),
        (oids[4],'IQ5001','кварц','Jumbo 3300×1650',2.5,168000),
    ]:
        conn.execute("INSERT INTO order_materials(order_id,article,material_type,slab_type,bought_qty,cost) VALUES(?,?,?,?,?,?)",(oid,art,mtype,slab,qty,cost))
    conn.commit()
    S=get_settings()
    for oid,mat,pt,sink,slab,sq,lmm,art,mid,iid,hids,mount in [
        (oids[0],'акрил','столешница',None,'акрил 3680×760',1.25,200,'SSA340',1,2,[3],'штат'),
        (oids[0],'акрил','мойка','стандарт','акрил 3680×760',0,0,'SSA340',2,None,[],'не нужен'),
        (oids[1],'кварц','столешница',None,'Jumbo 3300×1650',1.0,0,'IQ5001',1,2,[3,4],'штат'),
        (oids[1],'акрил','подоконник',None,'акрил 3680×760',0.5,100,'SSA185',2,None,[],'не нужен'),
        (oids[2],'акрил','подоконник',None,'акрил 3680×760',2.0,0,'SSA220',1,2,[3],'штат'),
        (oids[3],'кварц','столешница',None,'Jumbo 3200×1600',1.5,300,'IQ3010',1,2,[3,4],'штат'),
        (oids[4],'кварц','столешница',None,'Jumbo 3300×1650',2.0,400,'IQ5001',1,2,[3],'штат'),
        (oids[4],'акрил','мойка','вега','акрил 3680×760',0,0,'',2,None,[],'не нужен'),
    ]:
        el={'material':mat,'product_type':pt,'sink_type':sink or '','slab_type':slab,'sheets_qty':sq,'leftover_mm':lmm,'maker_id':mid,'installer_id':iid,'mount_type':mount}
        zm,zu,zh,ze,zmeas=calc_zp(el,len(hids),S)
        cur=conn.cursor()
        cur.execute("INSERT INTO elements(order_id,material,product_type,sink_type,article,slab_type,sheets_qty,leftover_mm,maker_id,installer_id,mount_type,zp_maker,zp_installer,zp_helpers,zp_extra,zp_measurer) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (oid,mat,pt,sink or '',art,slab,sq,lmm,mid,iid,mount,zm,zu,zh,ze,zmeas))
        el_id=cur.lastrowid
        for hid in hids: conn.execute("INSERT INTO element_helpers(element_id,employee_id) VALUES(?,?)",(el_id,hid))
    conn.commit()
    for oid,pdate,amt,method in [
        (oids[0],d(44),40000,'нал'),(oids[0],d(4),45000,'безнал'),
        (oids[1],d(37),60000,'нал'),(oids[1],d(3),60000,'безнал'),
        (oids[2],d(25),30000,'нал'),(oids[2],d(2),35000,'перевод'),
        (oids[3],d(18),50000,'нал'),
        (oids[4],d(8),70000,'нал'),
    ]:
        conn.execute("INSERT INTO order_payments(order_id,pay_date,amount,method) VALUES(?,?,?,?)",(oid,pdate,amt,method))
    for oid,name,qty,unit,price in [
        (oids[0],'Клей акриловый',2,'тюб',450),
        (oids[1],'Клей для кварца',1,'тюб',650),
        (oids[2],'Шлифбумага P220',3,'шт',120),
    ]:
        conn.execute("INSERT INTO consumables(order_id,name,qty,unit,price) VALUES(?,?,?,?,?)",(oid,name,qty,unit,price))
    conn.commit(); conn.close()
    return True

@app.route('/demo/load', methods=['POST'])
@login_required  
def demo_load():
    if _seed_demo_data():
        flash('✅ Демо-данные загружены', 'success')
    else:
        flash('Демо не загружено — уже есть заказы', 'error')
    return redirect('/orders')

@app.route('/demo')
@login_required
def demo_page():
    conn=get_db()
    cnt=conn.execute("SELECT COUNT(*) as c FROM orders").fetchone()['c']
    conn.close()
    return render_template('demo.html', orders_count=cnt)


with app.app_context():
    init_db()
    # Автозагрузка демо-данных если база пустая (только в DEMO_MODE)
    if DEMO_MODE:
        try:
            if _seed_demo_data():
                print("✅ Демо-данные загружены автоматически")
        except Exception as e:
            print(f"⚠️ Ошибка загрузки демо: {e}")

if os.environ.get('WERKZEUG_RUN_MAIN')!='true':
    start_scheduler()

if __name__=='__main__':
    app.run(debug=False,host='0.0.0.0',port=int(os.environ.get('PORT',5000)))
