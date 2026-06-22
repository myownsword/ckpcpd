import sys
import io
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

import os

DB_FILE = 'inventory_fix_test.db'
for f in [DB_FILE, DB_FILE + '-wal', DB_FILE + '-shm']:
    if os.path.exists(f):
        try:
            os.remove(f)
        except Exception:
            pass

import app as app_module
app = app_module.app
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + os.path.abspath(DB_FILE)

from app import (
    db, Batch, CheckOrder, CheckItem, Adjustment,
    STATUS_PENDING, STATUS_CONFIRMED, STATUS_RETURNED, STATUS_DRAFT
)

with app.app_context():
    db.drop_all()
    db.create_all()
    db.session.commit()


def p(tag, cond, detail=""):
    mark = "[PASS]" if cond else "[FAIL]"
    print(f"{mark} {tag} {detail}")
    assert cond, f"FAILED: {tag} {detail}"


client = app.test_client()
client.testing = True

print("=" * 70)
print("1. 登录 keeper / 初始化批次")
print("=" * 70)

r = client.post('/login', data=dict(username='keeper', password='123456'), follow_redirects=True)
assert r.status_code == 200

with app.app_context():
    B1 = Batch(batch_no='B202601001', product_code='P001',
               product_name='螺纹钢φ12', location='A-01-01', book_qty=500, unit='吨')
    B2 = Batch(batch_no='B202601002', product_code='P002',
               product_name='钢板3mm', location='A-02-01', book_qty=300, unit='张')
    B3 = Batch(batch_no='B202601003', product_code='P003',
               product_name='钢管DN50', location='B-01-02', book_qty=1000, unit='米')
    B4 = Batch(batch_no='B202601004', product_code='P004',
               product_name='焊条', location='C-01', book_qty=50, unit='箱')
    B5 = Batch(batch_no='B202601005', product_code='P005',
               product_name='螺栓M12', location='C-02-01', book_qty=80, unit='包')
    db.session.add_all([B1, B2, B3, B4, B5])
    db.session.commit()
    bids = [B1.id, B2.id, B3.id, B4.id, B5.id]
    print(f"  B1={B1.id}, B2={B2.id}, B3={B3.id}, B4={B4.id}, B5={B5.id}")

print()
print("=" * 70)
print("场景1：零差异确认 — 所有实盘=账面")
print("=" * 70)

data = {
    'batch_ids': [str(bids[0]), str(bids[1]), str(bids[2])],
    f'actual_qty_{bids[0]}': '500',
    f'actual_qty_{bids[1]}': '300',
    f'actual_qty_{bids[2]}': '1000',
    f'diff_reason_{bids[0]}': '',
    f'diff_reason_{bids[1]}': '',
    f'diff_reason_{bids[2]}': '',
    'action': 'submit',
}
r = client.post('/orders/new', data=data, follow_redirects=True)
p('Scenario1 submit ok', r.status_code == 200, f'HTTP {r.status_code}')

with app.app_context():
    order1 = CheckOrder.query.order_by(CheckOrder.id.desc()).first()
    p('Scenario1 order pending', order1.status == STATUS_PENDING, f'status={order1.status}')
    oid1 = order1.id
    print(f"  -> order1.id = {oid1}")

client.get('/logout', follow_redirects=True)
client.post('/login', data=dict(username='supervisor', password='123456'), follow_redirects=True)

r = client.post(f'/orders/{oid1}/review', data={
    'action': 'confirm',
    'supervisor_remark': '场景1测试：零差异',
}, follow_redirects=True)
p('Scenario1 confirm HTTP ok', r.status_code == 200)

with app.app_context():
    order1 = CheckOrder.query.get(oid1)
    adjs1 = Adjustment.query.filter_by(order_id=oid1).all()
    p('Scenario1 adjustments count = 3条', len(adjs1) == 3, f'实际{len(adjs1)}条')
    p('Scenario1 零差异 adjust_qty ALL == 0', all(a.adjust_qty == 0 for a in adjs1))

    print("  调整记录明细：")
    for a in adjs1:
        print(f"    batch_id={a.batch_id}, before={a.before_qty}, adjust={a.adjust_qty}, after={a.after_qty}, reason='{a.reason}'")

    p('Scenario1 batch book_qty unchanged',
      Batch.query.get(bids[0]).book_qty == 500 and
      Batch.query.get(bids[1]).book_qty == 300 and
      Batch.query.get(bids[2]).book_qty == 1000,
      f"B1={Batch.query.get(bids[0]).book_qty}, B2={Batch.query.get(bids[1]).book_qty}, B3={Batch.query.get(bids[2]).book_qty}")
    zero_reasons = [a.reason for a in adjs1]
    p('Scenario1 adjust_qty=0 reason含零差异标识',
      any('零差异' in (r or '') or '一致' in (r or '') for r in zero_reasons))

print()
print("=" * 70)
print("场景2：混合差异确认 — 盘盈 + 盘亏 + 零差异")
print("=" * 70)

client.get('/logout', follow_redirects=True)
client.post('/login', data=dict(username='keeper', password='123456'), follow_redirects=True)

data2 = {
    'batch_ids': [str(bids[0]), str(bids[1]), str(bids[3])],
    f'actual_qty_{bids[0]}': '550',
    f'actual_qty_{bids[1]}': '280',
    f'actual_qty_{bids[3]}': '50',
    f'diff_reason_{bids[0]}': '上月漏记入库，本月补齐',
    f'diff_reason_{bids[1]}': '运输损耗，部分锈蚀报废',
    f'diff_reason_{bids[3]}': '',
    'action': 'submit',
}
r = client.post('/orders/new', data=data2, follow_redirects=True)
p('Scenario2 submit ok', r.status_code == 200)

with app.app_context():
    order2 = CheckOrder.query.order_by(CheckOrder.id.desc()).first()
    oid2 = order2.id
    p('Scenario2 order pending', order2.status == STATUS_PENDING, f'status={order2.status}')
    print(f"  -> order2.id = {oid2}")

client.get('/logout', follow_redirects=True)
client.post('/login', data=dict(username='supervisor', password='123456'), follow_redirects=True)

r = client.post(f'/orders/{oid2}/review', data={
    'action': 'confirm',
    f'opinion_{bids[0]}': '盘盈核实正确',
    f'opinion_{bids[1]}': '盘亏核实正确',
    f'opinion_{bids[3]}': '零差异一致',
    'supervisor_remark': '混合差异测试',
}, follow_redirects=True)
p('Scenario2 confirm ok', r.status_code == 200)

with app.app_context():
    adjs2 = Adjustment.query.filter_by(order_id=oid2).all()
    p('Scenario2 adjustments count = 3条', len(adjs2) == 3, f'实际{len(adjs2)}条')
    adj2_map = {a.batch_id: a for a in adjs2}
    print("  调整记录明细：")
    for a in adjs2:
        print(f"    batch={a.batch_id}, before={a.before_qty}, adjust={a.adjust_qty:+d}, after={a.after_qty}")
    p('Scenario2 B1 adjust_qty=+50盘盈', adj2_map[bids[0]].adjust_qty == 50)
    p('Scenario2 B2 adjust_qty=-20盘亏', adj2_map[bids[1]].adjust_qty == -20)
    p('Scenario2 B4 adjust_qty=0零差异', adj2_map[bids[3]].adjust_qty == 0)

    b1_now = Batch.query.get(bids[0]).book_qty
    b2_now = Batch.query.get(bids[1]).book_qty
    b3_now = Batch.query.get(bids[2]).book_qty
    b4_now = Batch.query.get(bids[3]).book_qty
    b5_now = Batch.query.get(bids[4]).book_qty
    p('Scenario2 B1 500→550', b1_now == 550, f'实际 {b1_now}')
    p('Scenario2 B2 300→280', b2_now == 280, f'实际 {b2_now}')
    p('Scenario2 B3 未变==1000', b3_now == 1000, f'实际 {b3_now}')
    p('Scenario2 B4 未变==50', b4_now == 50, f'实际 {b4_now}')
    p('Scenario2 B5 未变==80', b5_now == 80, f'实际 {b5_now}')

    snapshot_before = {
        'b1': b1_now, 'b2': b2_now, 'b3': b3_now, 'b4': b4_now, 'b5': b5_now,
        'adj_total': Adjustment.query.count(),
        'orders_confirmed': CheckOrder.query.filter_by(status=STATUS_CONFIRMED).count()
    }

print()
print("=" * 70)
print("场景3：重复确认拒绝")
print("=" * 70)

r = client.post(f'/orders/{oid2}/review', data={
    'action': 'confirm',
    'supervisor_remark': '重复确认测试',
}, follow_redirects=True)
p('Scenario3 repeat confirm HTTP ok', r.status_code == 200)

body3 = r.data.decode('utf-8', errors='replace')
p('Scenario3 flash 含禁止重复确认提示',
  ('禁止重复确认' in body3 or '不允许确认' in body3 or '当前状态不允许' in body3 or '禁止重复' in body3),
  'body已包含拒绝提示' if '禁止重复' in body3 else 'body未找到关键词')

with app.app_context():
    adjs2_now = Adjustment.query.filter_by(order_id=oid2).count()
    p('Scenario3 场景2 adjust count 仍为3条', adjs2_now == 3, f'实际{adjs2_now}条')
    p('Scenario3 订单状态仍然 confirmed', CheckOrder.query.get(oid2).status == STATUS_CONFIRMED)
    p('Scenario3 总调整记录未重复增加', Adjustment.query.count() == snapshot_before['adj_total'])

print()
print("=" * 70)
print("场景4：重启一致性（模拟会话失效+重连）")
print("=" * 70)

with app.app_context():
    db.session.expire_all()
    db.session.remove()

    b1_a = Batch.query.get(bids[0]).book_qty
    b2_a = Batch.query.get(bids[1]).book_qty
    b3_a = Batch.query.get(bids[2]).book_qty
    b4_a = Batch.query.get(bids[3]).book_qty
    b5_a = Batch.query.get(bids[4]).book_qty
    adj_after = Adjustment.query.count()
    orders_after = CheckOrder.query.filter_by(status=STATUS_CONFIRMED).count()
    snapshot_after = {
        'b1': b1_a, 'b2': b2_a, 'b3': b3_a, 'b4': b4_a, 'b5': b5_a,
        'adj_total': adj_after, 'orders_confirmed': orders_after,
    }
    print(f"  Before restart: {snapshot_before}")
    print(f"  After restart : {snapshot_after}")
    p('Scenario4 批次库存 Before == After', snapshot_before == snapshot_after,
      f"\n    Before: {snapshot_before}\n    After : {snapshot_after}")
    p('Scenario4 场景1调整记录仍3条', Adjustment.query.filter_by(order_id=oid1).count() == 3)
    p('Scenario4 场景2调整记录仍3条', Adjustment.query.filter_by(order_id=oid2).count() == 3)
    p('Scenario4 汇总调整记录共6条', Adjustment.query.count() == 6,
      f"实际共{Adjustment.query.count()}条")
    p('Scenario4 Batch B1=550 / B2=280 / B3=1000 / B4=50 / B5=80',
      b1_a == 550 and b2_a == 280 and b3_a == 1000 and b4_a == 50 and b5_a == 80)

    print()
    print("  完整调整记录流水：")
    all_adj = Adjustment.query.order_by(Adjustment.id.asc()).all()
    for a in all_adj:
        print(f"    #{a.id} order={a.order_id} batch_id={a.batch_id} "
              f"before={a.before_qty} adjust={a.adjust_qty:+d} after={a.after_qty} "
              f"reason=\"{a.reason}\"")

print()
print("=" * 70)
print(" 全部场景测试通过 🎉")
print("=" * 70)
