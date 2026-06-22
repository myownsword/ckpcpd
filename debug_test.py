import requests
import re

BASE = 'http://127.0.0.1:5000'
s = requests.Session()
all_pass = True

def check(name, cond, detail=''):
    global all_pass
    status = 'PASS' if cond else 'FAIL'
    print(f'[{status}] {name}')
    if not cond:
        all_pass = False
        if detail:
            print(f'  -> {detail}')

print('='*50)
# 10. 调试：已确认单据不能再改
print('\n【调试第10项】')
# 登录主管
s.post(f'{BASE}/login', data={'username': 'supervisor', 'password': '123456'}, allow_redirects=True)
r = s.get(f'{BASE}/orders/1/edit', allow_redirects=False)
print(f'  GET /orders/1/edit status={r.status_code}')
print(f'  Location header: {r.headers.get("Location","")}')
print(f'  redirect url: {r.url if hasattr(r, "url") else "N/A"}')

# 如果是302，跟随一次看看
r2 = s.get(f'{BASE}/orders/1/edit', allow_redirects=True)
print(f'  After redirect URL: {r2.url}')
print(f'  Flash message present: {"不允许编辑" in r2.text or "当前状态不允许" in r2.text}')
print(f'  Page title: {re.search(r"<title>(.*?)</title>", r2.text).group(1) if re.search(r"<title>(.*?)</title>", r2.text) else "?"}')

# 14项调试导出
print('\n【调试第14项 - 导出】')
r = s.get(f'{BASE}/orders/1/export')
print(f'  status: {r.status_code}')
dispo = r.headers.get('Content-Disposition','')
ctype = r.headers.get('Content-Type','')
print(f'  Content-Disposition: {dispo}')
print(f'  Content-Type: {ctype}')
print(f'  contains 盘点差异: {"盘点差异" in dispo}')
print(f'  contains PD: {"PD" in dispo}')

r = s.get(f'{BASE}/export_diff')
print(f'  export_diff status: {r.status_code}')
print()

# 17项验证
print('【17项详细 - 确认后库存】')
r = s.get(f'{BASE}/batches')
# 找每个批次的账面数
for m in re.finditer(r'<tr>(.*?)</tr>', r.text, re.S):
    row = m.group(1)
    if 'B20260100' in row:
        cells = re.findall(r'<td[^>]*>(.*?)</td>', row, re.S)
        clean = [re.sub(r'<[^>]+>', '', c).strip() for c in cells]
        # 只打印非空
        if any(c for c in clean):
            print(f'  {clean}')
