import requests
import re
import traceback

BASE = 'http://127.0.0.1:5000'
s = requests.Session()
results = []

def log(msg):
    with open('simple_test.log', 'a') as f:
        f.write(msg + '\n')
    print(msg)

def ok(name, cond, detail=''):
    status = 'PASS' if cond else 'FAIL'
    line = f'[{status}] {name}'
    if detail:
        line += ' | ' + str(detail)
    log(line)

log('START')
try:
    r = s.post(f'{BASE}/login', data={'username': 'supervisor', 'password': '123456'},
               allow_redirects=True, timeout=15)
    ok('Login supervisor', r.status_code == 200, r.status_code)

    r = s.get(f'{BASE}/orders', timeout=15)
    oids = list(dict.fromkeys(re.findall(r'/orders/(\d+)', r.text)))
    ok('Orders page', len(oids) > 0, oids[:5])
    oid = oids[0] if oids else '1'

    # Export 1
    try:
        r = s.get(f'{BASE}/orders/{oid}/export', timeout=15)
        d = r.headers.get('Content-Disposition', '')
        ok('Export CSV status', r.status_code == 200, r.status_code)
        ok('Export filename has PD', 'PD' in d, d)
        ok('Export filename has csv', '.csv' in d, d)
        ok('Export has data', len(r.content) > 50, len(r.content))
    except Exception as e:
        ok('Export single', False, repr(e))

    # Export summary
    try:
        r = s.get(f'{BASE}/export_diff', timeout=15)
        ok('Export diff status', r.status_code == 200, r.status_code)
    except Exception as e:
        ok('Export diff', False, repr(e))

    # Supervisor home stats
    try:
        r = s.get(f'{BASE}/', timeout=15)
        ok('Home has pending label', '\u5f85\u590d\u6838\u76d8\u70b9\u5355' in r.text)
        ok('Home has high diff label', '\u9ad8\u5dee\u5f02\u6279\u6b21\u6570' in r.text)
        h2s = re.findall(r'<h2[^>]*>(\d+)</h2>', r.text)
        ok('Home has 3 stat numbers', len(h2s) >= 3, h2s)
        ok('Pending >= 1', int(h2s[0]) >= 1 if h2s else False, h2s)
    except Exception as e:
        ok('Home stats', False, repr(e))

    # Consistency: Adjustments and batches
    try:
        r = s.get(f'{BASE}/adjustments', timeout=15)
        nrows = len(re.findall(r'<tr>', r.text))
        ok('Adjustments exist', nrows >= 2, nrows)

        r = s.get(f'{BASE}/batches', timeout=15)
        ok('Batch B2=280', '280' in r.text)
        ok('Batch B3=1200', '1200' in r.text)
    except Exception as e:
        ok('Consistency check', False, repr(e))

except Exception as e:
    log('FATAL: ' + repr(e))
    traceback.print_exc()

log('END')
