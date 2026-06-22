import requests
import re

BASE = 'http://127.0.0.1:5000'
s = requests.Session()
TIMEOUT = 15
results = []

def ok(name, cond, detail=''):
    results.append(('PASS' if cond else 'FAIL', name, detail))

# Login as supervisor
r = s.post(f'{BASE}/login', data={'username': 'supervisor', 'password': '123456'},
           allow_redirects=True, timeout=TIMEOUT)
ok('1. Supervisor login', r.status_code == 200)

# Find an order
r = s.get(f'{BASE}/orders', timeout=TIMEOUT)
oids = list(dict.fromkeys(re.findall(r'/orders/(\d+)', r.text)))
oid = oids[0] if oids else '1'
ok('2. Orders page loads', len(oids) > 0, f'oids={oids}')

# 14. Export CSV tests
try:
    r = s.get(f'{BASE}/orders/{oid}/export', timeout=TIMEOUT)
    dispo = r.headers.get('Content-Disposition','')
    ctype = r.headers.get('Content-Type','')
    ok('3. Export order status 200', r.status_code == 200)
    ok('4. Export filename has pan-dian', '\u76d8\u70b9\u5dee\u5f02' in dispo or 'PD' in dispo, f'Dispo={dispo[:80]}')
    ok('5. Export filename has .csv', '.csv' in dispo)
    ok('6. Export content type', 'csv' in ctype.lower())
    ok('7. Export content not empty', len(r.content) > 100)

    r = s.get(f'{BASE}/export_diff', timeout=TIMEOUT)
    ok('8. Export diff summary status 200', r.status_code == 200)
    ok('9. Export diff summary not empty', len(r.content) > 50)
except Exception as e:
    ok('14. Export CSV tests', False, str(e))

# 16. Supervisor homepage stats
try:
    # Logout, create pending order for stats
    s.get(f'{BASE}/logout', timeout=TIMEOUT)
    s.post(f'{BASE}/login', data={'username': 'keeper', 'password': '123456'},
           allow_redirects=True, timeout=TIMEOUT)
    # Create high-diff pending order
    s.post(f'{BASE}/orders/new', data={
        'batch_ids': ['1','2'],
        'actual_qty_1': '100',
        'actual_qty_2': '500',
        'diff_reason_1': 'Lost 400 high diff',
        'diff_reason_2': 'Surplus high diff',
        'action': 'submit'
    }, allow_redirects=True, timeout=TIMEOUT)

    # Supervisor login and check home
    s.get(f'{BASE}/logout', timeout=TIMEOUT)
    s.post(f'{BASE}/login', data={'username': 'supervisor', 'password': '123456'},
           allow_redirects=True, timeout=TIMEOUT)
    r = s.get(f'{BASE}/', timeout=TIMEOUT)
    ok('10. Home page shows pending count text',
       '\u5f85\u590d\u6838\u76d8\u70b9\u5355' in r.text)
    ok('11. Home page shows high diff text',
       '\u9ad8\u5dee\u5f02\u6279\u6b21\u6570' in r.text)
    # Extract count numbers
    all_nums = re.findall(r'<h2[^>]*>(\d+)</h2>', r.text)
    ok('12. Home has stat numbers', len(all_nums) >= 3, f'nums={all_nums}')
    pending_cnt = int(all_nums[0]) if all_nums else -1
    ok('13. Pending count > 0 (at least one pending)', pending_cnt >= 1,
       f'pending={pending_cnt}')
except Exception as e:
    ok('16. Supervisor stats test', False, str(e))

# 15 & 17. Consistency
try:
    r = s.get(f'{BASE}/adjustments', timeout=TIMEOUT)
    n_adj = len(re.findall(r'<tr>', r.text))
    ok('14. Adjustments page has rows', n_adj > 3, f'rows={n_adj}')
    ok('15. Adjustments page has header',
       '\u8c03\u6574\u524d' in r.text and '\u8c03\u6574\u6570' in r.text)

    r = s.get(f'{BASE}/batches', timeout=TIMEOUT)
    # Check B1=500 (no change), B2=280, B3=1200, B4=50 (original if not confirmed)
    # or some have changes
    has_280 = '280' in r.text
    has_1200 = '1200' in r.text
    ok('16. Batch B2 has updated qty 280', has_280)
    ok('17. Batch B3 has updated qty 1200', has_1200)
except Exception as e:
    ok('15/17. Consistency test', False, str(e))

# Write results
with open('final_results.txt', 'w') as f:
    f.write('=== FINAL TEST RESULTS (14-17) ===\n\n')
    passed = 0
    failed = 0
    for st, name, detail in results:
        line = f'[{st}] {name}'
        if detail:
            line += f' | {detail}'
        f.write(line + '\n')
        print(line)
        if st == 'PASS':
            passed += 1
        else:
            failed += 1
    f.write(f'\nTotal: {passed+failed}, Passed: {passed}, Failed: {failed}\n')
    print(f'\nTotal: {passed+failed}, Passed: {passed}, Failed: {failed}')
