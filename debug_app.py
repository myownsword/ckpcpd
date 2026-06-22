import sys
import io
import traceback
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')
sys.path.insert(0, r'e:\jianzhiworkspace\ckpcpd')

from app import app, db, init_db

with app.app_context():
    init_db()
    client = app.test_client()

print("Testing login...")
try:
    r = client.post('/login', data={'username':'supervisor','password':'123456'}, follow_redirects=False)
    print(f'Login response status: {r.status_code}')
    print(f'Login headers: {dict(r.headers)}')
except Exception as e:
    print("Login exception:")
    traceback.print_exc()

print("\nTesting home directly...")
try:
    with client.session_transaction() as sess:
        sess['username'] = 'supervisor'
        sess['role'] = 'supervisor'
        sess['name'] = '主管老王'
    r = client.get('/', follow_redirects=False)
    print(f'Home status: {r.status_code}')
    if r.status_code != 200:
        print(f'Home response data: {r.data[:2000]}')
except Exception as e:
    print("Home exception:")
    traceback.print_exc()

print("\nTesting order detail page (need an order first)...")
try:
    with client.session_transaction() as sess:
        sess['username'] = 'keeper'
        sess['role'] = 'keeper'
        sess['name'] = '仓管员小李'
    r = client.post('/orders/new', data={
        'batch_ids': ['1','2'],
        'actual_qty_1': '500',
        'actual_qty_2': '240',
        'diff_reason_2': 'Loss 60',
        'action': 'submit'
    }, follow_redirects=True)
    print(f'Create order status: {r.status_code}')
    from app import CheckOrder
    with app.app_context():
        order = CheckOrder.query.first()
        if order:
            oid = order.id
            print(f'Created order id: {oid}')
            with client.session_transaction() as sess:
                sess['username'] = 'supervisor'
                sess['role'] = 'supervisor'
                sess['name'] = '主管老王'
            r = client.get(f'/orders/{oid}')
            print(f'Order detail status: {r.status_code}')
            if r.status_code != 200:
                print(f'Error: {r.data[:3000]}')
except Exception as e:
    print("Order test exception:")
    traceback.print_exc()
