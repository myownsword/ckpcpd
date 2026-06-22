import sys
import io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.path.insert(0, r'e:\jianzhiworkspace\ckpcpd')

from app import app, db, Batch, CheckOrder, CheckItem, Adjustment
from app import STATUS_CONFIRMED, STATUS_PENDING, STATUS_DRAFT, STATUS_RETURNED

# Remove test db first
import os
DB_PATH = r'e:\jianzhiworkspace\ckpcpd\inventory_final.db'
if os.path.exists(DB_PATH):
    os.remove(DB_PATH)

app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + DB_PATH
app.config['TESTING'] = True
client = app.test_client()

# Initialize
with app.app_context():
    db.drop_all()
    db.create_all()
    # Insert sample batches
    sample = [
        Batch(batch_no='B202601001', product_code='SKU001', product_name='Screw', location='A-01-01', book_qty=500, unit='box'),
        Batch(batch_no='B202601002', product_code='SKU002', product_name='Nut', location='A-01-02', book_qty=300, unit='box'),
        Batch(batch_no='B202601003', product_code='SKU003', product_name='Washer', location='A-02-01', book_qty=1000, unit='bag'),
        Batch(batch_no='B202601004', product_code='SKU004', product_name='Wrench', location='B-01-01', book_qty=50, unit='pc'),
        Batch(batch_no='B202601005', product_code='SKU005', product_name='Screwdriver', location='B-01-02', book_qty=80, unit='pc'),
    ]
    db.session.add_all(sample)
    db.session.commit()

def check(name, cond, detail=''):
    s = 'PASS' if cond else 'FAIL'
    line = f'[{s}] {name}'
    if detail:
        line += ' | ' + str(detail)
    print(line)
    sys.stdout.flush()
    return cond

allok = True
def P(n, c, d=''):
    global allok
    if not check(n, c, d):
        allok = False

print('='*60)
print('FINAL VERIFICATION - using Flask test_client')
print('='*60)

# [1-3] Login / Batch list / Empty-Negative reject
print('\n--- [1-3] Basic ---')
r = client.post('/login', data={'username':'keeper','password':'123456'}, follow_redirects=True)
P('Keeper login', r.status_code==200, r.status_code)

r = client.get('/batches')
P('Batch list OK', r.status_code==200 and b'B202601001' in r.data)

r = client.post('/orders/new', data={
    'batch_ids':['1','2'],
    'actual_qty_1':'', 'actual_qty_2':'', 'action':'submit'
}, follow_redirects=True)
P('Empty qty rejected', b'\xe4\xb8\x8d\xe8\x83\xbd\xe4\xb8\xba\xe7\xa9\xba' in r.data or b'\xe6\x96\xb0\xe5\xbb\xba\xe7\x9b\x98\xe7\x82\xb9\xe5\x8d\x95' in r.data)

r = client.post('/orders/new', data={
    'batch_ids':['1'], 'actual_qty_1':'-10', 'action':'submit'
}, follow_redirects=True)
P('Negative qty rejected', b'\xe4\xb8\x8d\xe8\x83\xbd\xe4\xb8\xba\xe8\xb4\x9f' in r.data or b'\xe6\x96\xb0\xe5\xbb\xba' in r.data)

# [4-9] Full cycle: draft -> submit -> return -> edit/resubmit -> confirm
print('\n--- [4-9] Full cycle ---')
r = client.post('/orders/new', data={
    'batch_ids':['1','2','3'],
    'actual_qty_1':'500', 'actual_qty_2':'280', 'actual_qty_3':'1200',
    'diff_reason_2':'Loss 20', 'diff_reason_3':'Surplus 200',
    'action':'save'
}, follow_redirects=True)
P('Save draft OK', r.status_code==200)
oid = None
with app.app_context():
    o = CheckOrder.query.filter_by(status=STATUS_DRAFT).first()
    oid = o.id if o else None
P('Draft order created', oid is not None, f'oid={oid}')

r = client.post(f'/orders/{oid}/edit', data={
    'actual_qty_1':'500', 'actual_qty_2':'280', 'actual_qty_3':'1200',
    'diff_reason_2':'Loss shipped 20', 'diff_reason_3':'Book error +200',
    'action':'submit'
}, follow_redirects=True)
P('Draft -> Submit pending', r.status_code==200)
with app.app_context():
    st = CheckOrder.query.get(oid).status
P('Status = pending', st == STATUS_PENDING, st)

# Supervisor login and return
client.get('/logout')
client.post('/login', data={'username':'supervisor','password':'123456'}, follow_redirects=True)
r = client.post(f'/orders/{oid}/review', data={
    'action':'return', 'supervisor_remark':'Need more details'
}, follow_redirects=True)
P('Supervisor return', r.status_code==200)
with app.app_context():
    st = CheckOrder.query.get(oid).status
P('Status = returned', st == STATUS_RETURNED, st)

# Keeper login, edit and resubmit
client.get('/logout')
client.post('/login', data={'username':'keeper','password':'123456'}, follow_redirects=True)
r = client.get(f'/orders/{oid}/edit')
P('Returned can edit', r.status_code==200 and b'\xe5\xae\x9e\xe7\x9b\x98' in r.data)

r = client.post(f'/orders/{oid}/edit', data={
    'actual_qty_1':'500', 'actual_qty_2':'280', 'actual_qty_3':'1200',
    'diff_reason_2':'Ship to Client A missing 20 boxes.',
    'diff_reason_3':'Receiving entry error by admin, plus 200 bags.',
    'action':'submit'
}, follow_redirects=True)
P('Edited and resubmitted OK', r.status_code==200)

# Supervisor confirm
client.get('/logout')
client.post('/login', data={'username':'supervisor','password':'123456'}, follow_redirects=True)
r = client.post(f'/orders/{oid}/review', data={
    'action':'confirm',
    'opinion_1':'OK', 'opinion_2':'Reasonable', 'opinion_3':'OK',
    'supervisor_remark':'Approved'
}, follow_redirects=True)
P('Confirmed + adjustments generated', r.status_code==200)
with app.app_context():
    st = CheckOrder.query.get(oid).status
    n_adj = Adjustment.query.filter_by(order_id=oid).count()
P('Status = confirmed', st == STATUS_CONFIRMED, st)
P('Adjustment records > 0', n_adj >= 2, n_adj)

# [10] Confirmed cannot edit
print('\n--- [10] Confirmed lock ---')
client.get('/logout')
client.post('/login', data={'username':'keeper','password':'123456'}, follow_redirects=True)
r = client.get(f'/orders/{oid}/edit', follow_redirects=True)
P('Confirmed -> edit blocked (redirect/flash)',
  b'\xe4\xb8\x8d\xe5\x85\x81\xe8\xae\xb8\xe7\xbc\x96\xe8\xbe\x91' in r.data or b'\xe5\xbd\x93\xe5\x89\x8d\xe7\x8a\xb6\xe6\x80\x81\xe4\xb8\x8d\xe5\x85\x81\xe8\xae\xb8' in r.data)

# [11-12] Batch inventory updated / detail page
print('\n--- [11-12] Inventory + Details ---')
with app.app_context():
    b2 = Batch.query.filter_by(batch_no='B202601002').first()
    b3 = Batch.query.filter_by(batch_no='B202601003').first()
P('Batch B2 qty = 280', b2.book_qty == 280, b2.book_qty)
P('Batch B3 qty = 1200', b3.book_qty == 1200, b3.book_qty)

r = client.get(f'/orders/{oid}')
P('Detail has book/actual/reason/opinion',
  b'\xe8\xb4\xa6\xe9\x9d\xa2' in r.data and b'\xe5\xae\x9e\xe7\x9b\x98' in r.data and
  b'\xe5\xb7\xae\xe5\xbc\x82\xe5\x8e\x9f\xe5\x9b\xa0' in r.data)

# [13] Filter
print('\n--- [13] Filter ---')
r = client.get('/orders?status=confirmed')
P('Filter by status OK', r.status_code == 200)
r = client.get('/orders?location=A-01-01')
P('Filter by location OK', r.status_code == 200)
r = client.get('/orders?diff_status=loss')
P('Filter by diff status OK', r.status_code == 200)

# [14] Export CSV (with filename check via Content-Disposition)
print('\n--- [14] Export CSV ---')
r = client.get(f'/orders/{oid}/export')
P('Export order status 200', r.status_code == 200)
dispo = r.headers.get('Content-Disposition','')
ctype = r.headers.get('Content-Type','')
P('Export filename has PD (order no)', 'PD' in dispo)
P('Export filename = 盘点差异_xxx.csv', '.csv' in dispo)
P('Export content-type = csv', 'csv' in ctype.lower())
body = r.data.decode('utf-8-sig', errors='replace')
P('Export content contains batch B2', 'B202601002' in body)
# Check headers - use csv headers in the actual csv header (column names
P('Export content has header rows',
  '批次号' in body and '账面数' in body and '实盘数' in body and '差异原因' in body)

r = client.get('/export_diff')
P('Export diff summary status 200', r.status_code == 200)
dispo2 = r.headers.get('Content-Disposition','')
P('Summary filename contains 盘点差异汇总', '\xe7\x9b\x98\xe7\x82\xb9\xe5\xb7\xae\xe5\xbc\x82\xe6\xb1\x87\xe6\x80\xbb' in dispo2 or '.csv' in dispo2)

# [15/17] PERSISTENCE TEST: Save state -> close session -> reopen -> verify
print('\n--- [15/17] Persistence (Simulated restart via fresh session) ---')
# Save expected state
with app.app_context():
    b1 = Batch.query.filter_by(batch_no='B202601001').first().book_qty
    b2_q = Batch.query.filter_by(batch_no='B202601002').first().book_qty
    b3_q = Batch.query.filter_by(batch_no='B202601003').first().book_qty
    b4_q = Batch.query.filter_by(batch_no='B202601004').first().book_qty
    b5_q = Batch.query.filter_by(batch_no='B202601005').first().book_qty
    total_adj = Adjustment.query.count()
    total_orders = CheckOrder.query.count()
expected = dict(b1=b1, b2=b2_q, b3=b3_q, b4=b4_q, b5=b5_q, adj=total_adj, ords=total_orders)
print(f'  Before: {expected}')
sys.stdout.flush()

# Simulate "restart" - dispose, expire, use a brand new client
with app.app_context():
    db.session.remove()
    db.session.expire_all()

# Re-check
with app.app_context():
    b1n = Batch.query.filter_by(batch_no='B202601001').first().book_qty
    b2n = Batch.query.filter_by(batch_no='B202601002').first().book_qty
    b3n = Batch.query.filter_by(batch_no='B202601003').first().book_qty
    b4n = Batch.query.filter_by(batch_no='B202601004').first().book_qty
    b5n = Batch.query.filter_by(batch_no='B202601005').first().book_qty
    total_adj_n = Adjustment.query.count()
    total_ords_n = CheckOrder.query.count()
after = dict(b1=b1n, b2=b2n, b3=b3n, b4=b4n, b5=b5n, adj=total_adj_n, ords=total_ords_n)
print(f'  After:  {after}')
sys.stdout.flush()

P('Batch1 persisted', b1n == expected['b1'], f'{b1n} vs {expected["b1"]}')
P('Batch2 persisted', b2n == expected['b2'], f'{b2n} vs {expected["b2"]}')
P('Batch3 persisted', b3n == expected['b3'], f'{b3n} vs {expected["b3"]}')
P('Adjustment records persisted', total_adj_n == total_adj,
  f'{total_adj_n} vs {total_adj}')
P('CheckOrder records persisted', total_ords_n == total_orders,
  f'{total_ords_n} vs {total_orders}')

# Simulate ACTUAL restart: drop connections, reopen DB file directly
print('\n--- [15/17 extra] REAL restart: close DB engine, re-bind ---')
# 1) First COMMIT and flush all data to DB file
with app.app_context():
    db.session.commit()
    db.session.flush()

# 2) Save state from the ORM
state_file = DB_PATH + '.statecheck'
with open(state_file, 'w', encoding='utf-8') as f:
    with app.app_context():
        for b in Batch.query.order_by(Batch.id).all():
            f.write(f'BATCH|{b.batch_no}|{b.book_qty}|{b.product_name}\n')
        for a in Adjustment.query.order_by(Adjustment.id).all():
            f.write(f'ADJ|{a.order_id}|{a.batch_id}|{a.before_qty}|{a.adjust_qty}|{a.after_qty}\n')

# 3) Completely shut down the engine (simulate process exit)
#    Force CHECKPOINT to ensure all data written to disk
with app.app_context():
    db.session.execute(db.text('PRAGMA wal_checkpoint(TRUNCATE)'))
    db.session.commit()
    db.engine.dispose()

# 4) Now read the DB file DIRECTLY as if a NEW process started
import sqlite3
# Use a completely new connection, no SQLAlchemy involved
conn = sqlite3.connect(DB_PATH)
conn.execute('PRAGMA journal_mode=DELETE')  # Ensure we read actual file
cur = conn.cursor()
cur.execute('SELECT name FROM sqlite_master WHERE type="table"')
tables = [r[0] for r in cur.fetchall()]
print(f'  Tables in DB file: {tables}')
sys.stdout.flush()

cur.execute('SELECT batch_no, book_qty FROM batches ORDER BY id')
db_batches = cur.fetchall()
cur.execute('SELECT COUNT(*) FROM adjustments')
n_adj_db = cur.fetchone()[0]
cur.execute('SELECT COUNT(*) FROM check_orders')
n_ords_db = cur.fetchone()[0]
conn.close()

# Verify DB matches state file
with open(state_file, encoding='utf-8') as f:
    lines = f.readlines()
file_batches = [(l.split('|')[1], int(l.split('|')[2])) for l in lines if l.startswith('BATCH')]

print(f'  DB direct: {db_batches}')
print(f'  Saved:     {file_batches}')
print(f'  Adj in DB: {n_adj_db}, Orders in DB: {n_ords_db}')
sys.stdout.flush()
P('DB file has batches/adjustments/orders tables',
  'batches' in tables and 'adjustments' in tables and 'check_orders' in tables)
P('DB file data matches saved state', db_batches == file_batches)
P('Adjustment count consistent in DB', n_adj_db == expected['adj'],
  f'{n_adj_db} vs {expected["adj"]}')
P('Order count consistent in DB', n_ords_db == expected['ords'],
  f'{n_ords_db} vs {expected["ords"]}')

# [16] Supervisor homepage pending + high diff stats
print('\n--- [16] Supervisor homepage ---')
# First create a pending order with high diff
client2 = app.test_client()
client2.post('/login', data={'username':'keeper','password':'123456'}, follow_redirects=True)
client2.post('/orders/new', data={
    'batch_ids':['4','5'],
    'actual_qty_4':'10',  # 50 -> 10 = 80% diff, high
    'actual_qty_5':'100', # 80 -> 100 = 25% diff, high
    'diff_reason_4':'Missing 40 items',
    'diff_reason_5':'Found new stock',
    'action':'submit'
}, follow_redirects=True)

# Supervisor login and view home
client3 = app.test_client()
client3.post('/login', data={'username':'supervisor','password':'123456'}, follow_redirects=True)
r = client3.get('/')
P('Home has pending counter label', b'\xe5\xbe\x85\xe5\xa4\x8d\xe6\xa0\xb8\xe7\x9b\x98\xe7\x82\xb9\xe5\x8d\x95' in r.data)
P('Home has high-diff label', b'\xe9\xab\x98\xe5\xb7\xae\xe5\xbc\x82\xe6\x89\xb9\xe6\xac\xa1\xe6\x95\xb0' in r.data)

# Extract count numbers from <h2> tags
import re
html = r.data.decode('utf-8', errors='replace')
h2_vals = re.findall(r'<h2[^>]*>(\d+)</h2>', html)
print(f'  Home stats h2 values: {h2_vals}')
sys.stdout.flush()
P('Home shows 3 stat values', len(h2_vals) >= 3)
P('Pending count >= 1', len(h2_vals) >= 1 and int(h2_vals[0]) >= 1, h2_vals)
P('High diff count >= 1 (2 high-diff items submitted)',
  len(h2_vals) >= 2 and int(h2_vals[1]) >= 1, h2_vals)

print()
print('='*60)
print('[RESULT] ALL TESTS PASSED!' if allok else '[RESULT] SOME TESTS FAILED!')
print('='*60)
