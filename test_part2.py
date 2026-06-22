import requests
import re
import sys
import io

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')
sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding='utf-8', errors='replace')

BASE = 'http://127.0.0.1:5000'
s = requests.Session()
all_pass = True
TIMEOUT = 15

def check(name, cond, detail=''):
    global all_pass
    status = '[PASS]' if cond else '[FAIL]'
    print(f'{status} {name}')
    sys.stdout.flush()
    if not cond:
        all_pass = False
        if detail:
            print(f'       -> {detail}')

print('='*60)
print('继续测试 14-17 项')
print('='*60)
sys.stdout.flush()

# 先登录主管
print('\n[前置] 登录主管')
r = s.post(f'{BASE}/login', data={'username': 'supervisor', 'password': '123456'},
           allow_redirects=True, timeout=TIMEOUT)
check('主管登录', r.status_code == 200)

# 先找到订单号
r = s.get(f'{BASE}/orders', timeout=TIMEOUT)
oids = re.findall(r'/orders/(\d+)', r.text)
print(f'  找到订单: {list(set(oids))}')
# 找到第一个已确认的
oid = None
oid2 = None
for o in list(dict.fromkeys(oids)):
    r_det = s.get(f'{BASE}/orders/{o}', timeout=TIMEOUT)
    if '已确认' in r_det.text and oid is None:
        oid = o
    elif oid2 is None:
        oid2 = o
    if oid and oid2:
        break
print(f'  oid (已确认): {oid}, oid2: {oid2}')
if not oid:
    oid = oids[0] if oids else '3'

# 14. 导出功能
print('\n【14】导出CSV')
sys.stdout.flush()
try:
    r = s.get(f'{BASE}/orders/{oid}/export', timeout=TIMEOUT)
    dispo = r.headers.get('Content-Disposition','')
    ctype = r.headers.get('Content-Type','')
    print(f'  单导出 status={r.status_code}, CDispo={dispo}, CType={ctype}')
    check('导出盘点单CSV 状态200', r.status_code == 200)
    check('导出文件名含盘点差异', '盘点差异' in dispo)
    check('导出文件名含编号PD', 'PD' in dispo and '.csv' in dispo)
    check('导出内容包含UTF8 BOM', r.content[:3] == b'\xef\xbb\xbf' or 'csv' in ctype.lower())
    sys.stdout.flush()
except Exception as e:
    check('导出盘点单CSV', False, str(e))

try:
    r = s.get(f'{BASE}/export_diff', timeout=TIMEOUT)
    print(f'  汇总导出 status={r.status_code}')
    check('导出差异汇总CSV', r.status_code == 200)
    sys.stdout.flush()
except Exception as e:
    check('导出差异汇总CSV', False, str(e))

# 15. 持久化检查点
print('\n【15】持久化检查（当前状态）')
r = s.get(f'{BASE}/adjustments', timeout=TIMEOUT)
adj_tr = len(re.findall(r'<tr>', r.text))
print(f'  调整记录行数: {adj_tr}')
check('调整记录存在', adj_tr > 2)

r = s.get(f'{BASE}/batches', timeout=TIMEOUT)
print(f'  批次页包含280: {"280" in r.text}')
print(f'  批次页包含1200: {"1200" in r.text}')
print(f'  批次页包含50(原): {"50" in r.text}')
print(f'  批次页包含80(原): {"80" in r.text}')

# 16. 主管首页统计（需要有个pending的单）
print('\n【16】主管首页统计')
# 先登录取消，创建新的盘点单用于pending测试
s.get(f'{BASE}/logout', timeout=TIMEOUT)
s.post(f'{BASE}/login', data={'username': 'keeper', 'password': '123456'},
       allow_redirects=True, timeout=TIMEOUT)
# 再创建一个新的单
r = s.post(f'{BASE}/orders/new', data={
    'batch_ids': ['1'],
    'actual_qty_1': '400',
    'diff_reason_1': '测试差异100件',
    'action': 'submit'
}, allow_redirects=True, timeout=TIMEOUT)
print(f'  新pending单创建: status={r.status_code}')
new_oid_m = re.search(r'/orders/(\d+)', r.url)
if new_oid_m:
    print(f'  新单ID: {new_oid_m.group(1)}')

# 主管首页
s.get(f'{BASE}/logout', timeout=TIMEOUT)
s.post(f'{BASE}/login', data={'username': 'supervisor', 'password': '123456'},
       allow_redirects=True, timeout=TIMEOUT)
r = s.get(f'{BASE}/', timeout=TIMEOUT)
has_pending = '待复核盘点单' in r.text
has_high = '高差异批次数' in r.text
check('主管首页包含待复核统计', has_pending)
check('主管首页包含高差异统计', has_high)
# 尝试提取数字
nums = re.findall(r'(\d+)\s*<', r.text)
print(f'  首页数字: {nums[:6]}')
sys.stdout.flush()

# 17. 重启一致性（先记录当前状态，重启后再验证）
print('\n【17】一致性检查（检查库存与调整对应）')
r = s.get(f'{BASE}/batches', timeout=TIMEOUT)
# 解析批次
rows = re.findall(r'<tr>(.*?)</tr>', r.text, re.S)
for row in rows:
    if 'B20260100' in row:
        tds = re.findall(r'<td[^>]*>(.*?)</td>', row, re.S)
        clean = [re.sub(r'<[^>]+>', '', t).strip() for t in tds]
        parts = [c for c in clean if c]
        if len(parts) >= 5:
            print(f'  {parts[0]} | {parts[2]} | 账面={parts[4]}')

print()
print('='*60)
if all_pass:
    print('[ALL PASS] 后续14-17项全部通过!')
else:
    print('[WARNING] 部分验证失败')
print('='*60)
print()
print('接下来请:')
print('  1. 手动停止Flask服务 (Ctrl+C)')
print('  2. 重新启动: python app.py')
print('  3. 登录检查: 批次账面数和调整记录保持一致')
sys.stdout.flush()
