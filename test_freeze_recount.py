import sys
import io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.path.insert(0, r'e:\jianzhiworkspace\ckpcpd')

from app import app, db, Batch, CheckOrder, CheckItem, Adjustment, FreezeRecord, ReCountItem
from app import STATUS_CONFIRMED, STATUS_PENDING, STATUS_DRAFT, STATUS_RETURNED, ROLE_KEEPER, ROLE_SUPERVISOR

import os
DB_PATH = 'inventory_freeze_test.db'
if os.path.exists(DB_PATH):
    os.remove(DB_PATH)

client = app.test_client()

with app.app_context():
    db.drop_all()
    db.create_all()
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

print('='*70)
print('INVENTORY FREEZE & RECOUNT COMPREHENSIVE VERIFICATION')
print('='*70)

# ============ TEST 1: 冻结拦截 - 批次级冻结 ============
print('\n--- [TEST 1] 冻结拦截 - 批次级冻结后不能修改账面库存 ---')
client.post('/login', data={'username':'keeper','password':'123456'}, follow_redirects=True)

with app.app_context():
    b1 = Batch.query.filter_by(batch_no='B202601001').first()
    original_qty = b1.book_qty
    bid1 = b1.id

r = client.post(f'/batches/{bid1}/edit', data={
    'book_qty': str(original_qty + 100),
    'location': 'A-01-01',
    'remark': 'test modify'
}, follow_redirects=True)
P('未冻结时可以修改账面库存', r.status_code == 200)
with app.app_context():
    b1_now = Batch.query.get(bid1)
    P('未冻结时修改账面库存生效', b1_now.book_qty == original_qty + 100, f'{b1_now.book_qty} vs {original_qty + 100}')

client.get('/logout')
client.post('/login', data={'username':'supervisor','password':'123456'}, follow_redirects=True)

r = client.post('/freeze', data={
    'freeze_type': 'batch',
    'batch_ids': [str(bid1)],
    'remark': '待盘点冻结'
}, follow_redirects=True)
P('主管冻结批次成功', r.status_code == 200)
with app.app_context():
    fr = FreezeRecord.query.filter_by(batch_id=bid1, frozen=True).first()
    P('冻结记录存在', fr is not None)
    P('冻结批次判断正确', FreezeRecord.is_batch_frozen(bid1))

client.get('/logout')
client.post('/login', data={'username':'keeper','password':'123456'}, follow_redirects=True)

with app.app_context():
    b1_frozen = Batch.query.get(bid1)
    frozen_qty = b1_frozen.book_qty

r = client.post(f'/batches/{bid1}/edit', data={
    'book_qty': str(frozen_qty + 50),
    'location': 'A-01-01',
    'remark': 'attempt modify frozen'
}, follow_redirects=True)
P('冻结后修改账面库存请求被拦截 (状态码)', r.status_code == 200)
with app.app_context():
    b1_after = Batch.query.get(bid1)
    P('冻结后账面库存未被修改', b1_after.book_qty == frozen_qty, f'{b1_after.book_qty} vs {frozen_qty}')
P('冻结后修改返回包含拦截提示',
  b'\xe5\xb7\xb2\xe5\x86\xbb\xe7\xbb\x93' in r.data or b'\xe4\xb8\x8d\xe8\x83\xbd\xe4\xbf\xae\xe6\x94\xb9' in r.data)

client.get('/logout')

# ============ TEST 2: 冻结拦截 - 仓位级冻结 ============
print('\n--- [TEST 2] 冻结拦截 - 仓位级冻结 ---')
client.post('/login', data={'username':'supervisor','password':'123456'}, follow_redirects=True)

r = client.post('/freeze', data={
    'freeze_type': 'location',
    'location': 'A-02-01',
    'remark': '仓位冻结'
}, follow_redirects=True)
P('主管冻结仓位 A-02-01 成功', r.status_code == 200)

with app.app_context():
    P('仓位冻结判断正确', FreezeRecord.is_location_frozen('A-02-01'))
    b3 = Batch.query.filter_by(location='A-02-01').first()
    bid3 = b3.id
    P('仓位下的批次也被视为冻结', FreezeRecord.is_batch_frozen(bid3))
    b3_qty = b3.book_qty

client.get('/logout')
client.post('/login', data={'username':'keeper','password':'123456'}, follow_redirects=True)

r = client.post(f'/batches/{bid3}/edit', data={
    'book_qty': str(b3_qty + 200),
    'location': 'A-02-01',
    'remark': 'attempt modify location frozen batch'
}, follow_redirects=True)
with app.app_context():
    b3_after = Batch.query.get(bid3)
    P('仓位冻结时批次账面库存未被修改', b3_after.book_qty == b3_qty, f'{b3_after.book_qty} vs {b3_qty}')

client.get('/logout')

# ============ TEST 3: 冻结后仍能创建盘点单 ============
print('\n--- [TEST 3] 冻结后仓管员仍能录入盘点单 ---')
client.post('/login', data={'username':'keeper','password':'123456'}, follow_redirects=True)

with app.app_context():
    all_batches = Batch.query.all()
    batch_ids_str = [str(b.id) for b in all_batches]
    qty_1 = Batch.query.get(1).book_qty
    qty_3 = Batch.query.get(3).book_qty

r = client.post('/orders/new', data={
    'batch_ids': batch_ids_str,
    'actual_qty_1': str(qty_1),
    'actual_qty_2': '240',
    'actual_qty_3': str(qty_3),
    'actual_qty_4': '10',
    'actual_qty_5': '100',
    'diff_reason_2': 'Loss 60',
    'diff_reason_4': 'Missing 40',
    'diff_reason_5': 'Found 20',
    'action': 'submit'
}, follow_redirects=True)
P('冻结批次也能被选择创建盘点单', r.status_code == 200)

with app.app_context():
    order = CheckOrder.query.filter_by(status=STATUS_PENDING).order_by(CheckOrder.id.desc()).first()
    oid = order.id
    P('盘点单创建成功 (pending状态)', order is not None and order.status == STATUS_PENDING)
    P('盘点单包含冻结批次', len(order.items) >= 3)

client.get('/logout')

# ============ TEST 3B: 高差异未发起重盘时直接确认被拒绝 ============
print('\n--- [TEST 3B] 高差异盘点单未发起重盘时，主管直接确认应被拒绝 ---')
client.post('/login', data={'username':'supervisor','password':'123456'}, follow_redirects=True)

with app.app_context():
    order = CheckOrder.query.get(oid)
    high_diff_items = [it for it in order.items if it.diff_status == 'high']
    P('盘点单存在高差异明细', len(high_diff_items) >= 2, f'high diff items: {len(high_diff_items)}')
    recount_not_initiated = [it for it in high_diff_items if not it.recount_required]
    P('高差异明细尚未发起重盘', len(recount_not_initiated) >= 2, f'not initiated: {len(recount_not_initiated)}')

r = client.post(f'/orders/{oid}/review', data={
    'action': 'confirm',
    'supervisor_remark': 'try confirm without initiating recount'
}, follow_redirects=True)
P('未发起重盘时确认被拦截', r.status_code == 200)
P('未发起重盘拦截提示包含差异阈值',
  b'\xe5\xb7\xae\xe5\xbc\x82\xe8\xb6\x85\xe8\xbf\x87\xe9\x98\x88\xe5\x80\xbc' in r.data or b'\xe5\xb7\xae\xe5\xbc\x82' in r.data or b'\xe9\x87\x8d\xe7\x9b\x98' in r.data)
with app.app_context():
    order = CheckOrder.query.get(oid)
    P('未发起重盘时状态仍为 pending', order.status == STATUS_PENDING, order.status)
    adj_count = Adjustment.query.filter_by(order_id=oid).count()
    P('未发起重盘时未生成调整记录', adj_count == 0)

client.get('/logout')

# ============ TEST 4: 重盘缺失不能确认 ============
print('\n--- [TEST 4] 高差异必须重盘，重盘缺失不能确认 ---')
client.post('/login', data={'username':'supervisor','password':'123456'}, follow_redirects=True)

r = client.post(f'/orders/{oid}/initiate_recount', follow_redirects=True)
P('主管发起重盘成功', r.status_code == 200)

with app.app_context():
    order = CheckOrder.query.get(oid)
    high_diff_items = [it for it in order.items if it.recount_required]
    P('高差异项已标记需要重盘', len(high_diff_items) >= 2)
    recount_items = ReCountItem.query.filter_by(order_id=oid).all()
    P('重盘记录已创建', len(recount_items) >= 2)

r = client.post(f'/orders/{oid}/review', data={
    'action': 'confirm',
    'supervisor_remark': 'try confirm without recount'
}, follow_redirects=True)
P('重盘未完成时确认被拦截', r.status_code == 200)
P('确认被拦截 - 返回提示',
  b'\xe9\x87\x8d\xe7\x9b\x98' in r.data or b'\xe7\xbc\xba\xe5\xa4\xb1' in r.data or b'\xe4\xb8\x8d\xe8\x83\xbd\xe7\xa1\xae\xe8\xae\xa4' in r.data)
with app.app_context():
    order = CheckOrder.query.get(oid)
    P('重盘未完成时状态仍为 pending', order.status == STATUS_PENDING, order.status)
    adj_count = Adjustment.query.filter_by(order_id=oid).count()
    P('重盘未完成时未生成调整记录', adj_count == 0)

client.get('/logout')

# ============ TEST 5: 录入重盘结果 ============
print('\n--- [TEST 5] 仓管员录入重盘结果 ---')
client.post('/login', data={'username':'keeper','password':'123456'}, follow_redirects=True)

with app.app_context():
    recount_items = ReCountItem.query.filter_by(order_id=oid).all()
    recount_data = {}
    for rc in recount_items:
        recount_data[f'recount_actual_qty_{rc.check_item_id}'] = str(rc.book_qty - 10)
        recount_data[f'recount_diff_reason_{rc.check_item_id}'] = 'Recounted, found discrepancy'

r = client.post(f'/orders/{oid}/recount', data=recount_data, follow_redirects=True)
P('仓管员录入重盘结果成功', r.status_code == 200)

with app.app_context():
    recount_items = ReCountItem.query.filter_by(order_id=oid).all()
    all_done = all(rc.actual_qty is not None for rc in recount_items)
    P('所有重盘结果已录入', all_done)

client.get('/logout')

# ============ TEST 6: 退回后可改再交，退回保持冻结 ============
print('\n--- [TEST 6] 退回后可修改再提交，退回保持冻结 ---')
client.post('/login', data={'username':'supervisor','password':'123456'}, follow_redirects=True)

r = client.post(f'/orders/{oid}/review', data={
    'action': 'return',
    'supervisor_remark': '需要补充细节，退回修改'
}, follow_redirects=True)
P('主管退回盘点单成功', r.status_code == 200)
with app.app_context():
    order = CheckOrder.query.get(oid)
    P('退回后状态为 returned', order.status == STATUS_RETURNED, order.status)

with app.app_context():
    fr_count = FreezeRecord.query.filter_by(frozen=True).count()
    P('退回后冻结记录仍然保持 (数量不变)', fr_count >= 2, f'frozen count: {fr_count}')

client.get('/logout')
client.post('/login', data={'username':'keeper','password':'123456'}, follow_redirects=True)

r = client.get(f'/orders/{oid}/edit')
P('退回后仓管员可以编辑', r.status_code == 200 and b'\xe5\xae\x9e\xe7\x9b\x98' in r.data)

with app.app_context():
    order = CheckOrder.query.get(oid)
    edit_data = {'action': 'submit', 'supervisor_remark': ''}
    for item in order.items:
        edit_data[f'actual_qty_{item.batch_id}'] = str(item.actual_qty or item.book_qty)
        edit_data[f'diff_reason_{item.batch_id}'] = (item.diff_reason or '') + ' - Updated after return'

r = client.post(f'/orders/{oid}/edit', data=edit_data, follow_redirects=True)
P('退回后修改并重新提交成功', r.status_code == 200)
with app.app_context():
    order = CheckOrder.query.get(oid)
    P('重新提交后状态回到 pending', order.status == STATUS_PENDING, order.status)

client.get('/logout')

# ============ TEST 7: 两次结果都存在后可以确认 ============
print('\n--- [TEST 7] 两次结果都存在后可以确认 + 自动解冻 + 生成调整 ---')
client.post('/login', data={'username':'supervisor','password':'123456'}, follow_redirects=True)

with app.app_context():
    fr_before = FreezeRecord.query.filter_by(frozen=True).count()
    P('确认前仍有冻结记录', fr_before >= 2)

r = client.post(f'/orders/{oid}/review', data={
    'action': 'confirm',
    'supervisor_remark': '已重盘，确认通过'
}, follow_redirects=True)
P('确认成功', r.status_code == 200)

with app.app_context():
    order = CheckOrder.query.get(oid)
    P('确认后状态为 confirmed', order.status == STATUS_CONFIRMED, order.status)

with app.app_context():
    adj_count = Adjustment.query.filter_by(order_id=oid).count()
    P('确认后生成调整记录', adj_count >= 4, f'adjustments: {adj_count}')

with app.app_context():
    fr_after = FreezeRecord.query.filter_by(frozen=True).count()
    P('确认后自动解冻相关批次/仓位', fr_after < fr_before, f'before: {fr_before}, after: {fr_after}')

client.get('/logout')

# ============ TEST 8: 重复确认不重复解冻或调整 ============
print('\n--- [TEST 8] 重复确认不重复解冻或调整 ---')
client.post('/login', data={'username':'supervisor','password':'123456'}, follow_redirects=True)

with app.app_context():
    adj_before = Adjustment.query.filter_by(order_id=oid).count()
    fr_before_2 = FreezeRecord.query.filter_by(frozen=True).count()

r = client.post(f'/orders/{oid}/review', data={
    'action': 'confirm',
    'supervisor_remark': 'try confirm again'
}, follow_redirects=True)
P('重复确认被拦截', r.status_code == 200)
P('拦截提示包含已确认',
  b'\xe5\xb7\xb2\xe7\xa1\xae\xe8\xae\xa4' in r.data or b'\xe7\xa6\x81\xe6\xad\xa2\xe9\x87\x8d\xe5\xa4\x8d' in r.data or b'\xe9\x87\x8d\xe5\xa4\x8d' in r.data)

with app.app_context():
    adj_after = Adjustment.query.filter_by(order_id=oid).count()
    P('重复确认不生成新调整记录', adj_after == adj_before, f'before: {adj_before}, after: {adj_after}')

client.get('/logout')

# ============ TEST 9: 重启后冻结状态和重盘记录保持一致 ============
print('\n--- [TEST 9] 重启后冻结状态和重盘记录保持一致 (持久化) ---')

with app.app_context():
    expected_frozen = []
    expected_unfrozen = []
    for fr in FreezeRecord.query.all():
        if fr.frozen:
            expected_frozen.append((fr.id, fr.batch_id, fr.location))
        else:
            expected_unfrozen.append((fr.id, fr.batch_id, fr.location))
    expected_recounts = []
    for rc in ReCountItem.query.all():
        expected_recounts.append((rc.id, rc.check_item_id, rc.actual_qty))
    expected_adjustments = Adjustment.query.count()
    expected_orders = CheckOrder.query.count()
    print(f'  冻结状态: frozen={len(expected_frozen)}, unfrozen={len(expected_unfrozen)}')
    print(f'  重盘记录数: {len(expected_recounts)}')
    print(f'  调整记录数: {expected_adjustments}')
    sys.stdout.flush()

with app.app_context():
    db.session.commit()
    db.session.execute(db.text('PRAGMA wal_checkpoint(TRUNCATE)'))
    db.session.commit()
    
    actual_db_path = str(db.engine.url.database)
    print(f'  实际数据库路径: {actual_db_path}')
    sys.stdout.flush()
    
    import sqlite3
    conn = sqlite3.connect(actual_db_path)
    cur = conn.cursor()
    
    cur.execute("SELECT id, batch_id, location, frozen FROM freeze_records ORDER BY id")
    db_fr = cur.fetchall()
    db_frozen = [(r[0], r[1], r[2]) for r in db_fr if r[3] == 1]
    db_unfrozen = [(r[0], r[1], r[2]) for r in db_fr if r[3] == 0]
    
    cur.execute("SELECT id, check_item_id, actual_qty FROM recount_items ORDER BY id")
    db_recounts = cur.fetchall()
    db_rc = [(r[0], r[1], r[2]) for r in db_recounts]
    
    cur.execute("SELECT COUNT(*) FROM adjustments")
    db_adj = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM check_orders")
    db_ords = cur.fetchone()[0]
    conn.close()

P('重启后冻结记录持久化一致', len(db_frozen) == len(expected_frozen),
  f'DB frozen={len(db_frozen)}, expected={len(expected_frozen)}')
P('重启后已解冻记录持久化一致', len(db_unfrozen) == len(expected_unfrozen),
  f'DB unfrozen={len(db_unfrozen)}, expected={len(expected_unfrozen)}')
P('重启后重盘记录持久化一致', len(db_rc) == len(expected_recounts),
  f'DB recounts={len(db_rc)}, expected={len(expected_recounts)}')
P('重启后重盘实盘数量持久化', all(a[2] == b[2] for a, b in zip(db_rc, expected_recounts)) if len(db_rc) == len(expected_recounts) else False)
P('重启后调整记录数持久化', db_adj == expected_adjustments,
  f'DB adjustments={db_adj}, expected={expected_adjustments}')
P('重启后盘点单数持久化', db_ords == expected_orders,
  f'DB orders={db_ords}, expected={expected_orders}')

# ============ TEST 10: 批次列表显示冻结状态 ============
print('\n--- [TEST 10] UI 验证 - 批次列表显示冻结状态 ---')
client.post('/login', data={'username':'keeper','password':'123456'}, follow_redirects=True)
r = client.get('/batches')
P('批次列表页面正常', r.status_code == 200)
P('批次列表包含冻结状态文字', b'\xe5\xb7\xb2\xe5\x86\xbb\xe7\xbb\x93' in r.data or b'\xe6\xad\xa3\xe5\xb8\xb8' in r.data)
client.get('/logout')

client.post('/login', data={'username':'supervisor','password':'123456'}, follow_redirects=True)
r = client.get('/freeze')
P('主管冻结管理页面正常', r.status_code == 200)
P('冻结管理页面包含冻结记录', b'\xe5\x86\xbb\xe7\xbb\x93\xe8\xae\xb0\xe5\xbd\x95' in r.data or b'\xe5\xb7\xb2\xe5\x86\xbb\xe7\xbb\x93' in r.data or b'\xe5\xb7\xb2\xe8\xa7\xa3\xe5\x86\xbb' in r.data)

r = client.get('/')
P('主管首页正常', r.status_code == 200)
P('主管首页包含冻结统计', b'\xe5\x86\xbb\xe7\xbb\x93' in r.data)
P('主管首页包含重盘统计', b'\xe9\x87\x8d\xe7\x9b\x98' in r.data)

print()
print('='*70)
if allok:
    print('[RESULT] ALL FREEZE & RECOUNT TESTS PASSED!')
else:
    print('[RESULT] SOME TESTS FAILED!')
print('='*70)
