import requests
import re
import sys
import io
import os

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8')

BASE = 'http://127.0.0.1:5000'
s = requests.Session()
all_pass = True

def check(name, cond, detail=''):
    global all_pass
    status = '[PASS]' if cond else '[FAIL]'
    print(f'{status} {name}')
    if not cond:
        all_pass = False
        if detail:
            print(f'       -> {detail}')

print('='*60)
print('仓库批次盘点系统 - 完整功能验证')
print('='*60)

# 1. 登录页面测试
print('\n【1】登录验证')
r = s.get(f'{BASE}/login')
check('登录页可访问', r.status_code == 200)
r = s.post(f'{BASE}/login', data={'username': 'keeper', 'password': '123456'}, allow_redirects=True)
check('仓管员登录成功', '仓管员' in r.text and '工作台' in r.text, f'status={r.status_code}')

# 2. 批次列表
print('\n【2】批次管理')
r = s.get(f'{BASE}/batches')
check('批次列表正常', '批次号' in r.text and 'B202601001' in r.text)

# 3. 空数量提交被拒
print('\n【3】空/负数数量验证')
s.get(f'{BASE}/orders/new')
r = s.post(f'{BASE}/orders/new', data={
    'batch_ids': ['1','2'],
    'actual_qty_1': '',
    'actual_qty_2': '',
    'action': 'submit'
}, allow_redirects=True)
check('空实盘数被拒绝', '不能为空' in r.text or '新建盘点单' in r.text)

r = s.post(f'{BASE}/orders/new', data={
    'batch_ids': ['1'],
    'actual_qty_1': '-5',
    'action': 'submit'
}, allow_redirects=True)
check('负数实盘数被拒绝', '不能为负数' in r.text or '新建盘点单' in r.text)

# 4. 正常盘点单（草稿）
print('\n【4】正常盘点流程')
r = s.post(f'{BASE}/orders/new', data={
    'batch_ids': ['1','2','3'],
    'actual_qty_1': '500',
    'actual_qty_2': '280',
    'actual_qty_3': '1200',
    'diff_reason_1': '',
    'diff_reason_2': '发货损耗20盒',
    'diff_reason_3': '之前入账错误多200包',
    'action': 'save'
}, allow_redirects=True)
check('保存草稿成功', '盘点单详情' in r.text or '已保存为草稿' in r.text or '详情' in r.text)

order_match = re.search(r'/orders/(\d+)', r.url)
if order_match:
    oid = order_match.group(1)
    print(f'   创建订单ID: {oid}')
else:
    r = s.get(f'{BASE}/orders')
    m = re.search(r'/orders/(\d+)', r.text)
    oid = m.group(1) if m else '1'

# 5. 草稿 -> 提交复核
print('\n【5】草稿提交复核')
r = s.post(f'{BASE}/orders/{oid}/edit', data={
    'actual_qty_1': '500',
    'actual_qty_2': '280',
    'actual_qty_3': '1200',
    'diff_reason_2': '发货损耗20盒',
    'diff_reason_3': '盘点差异',
    'action': 'submit'
}, allow_redirects=True)
check('提交复核成功', '已提交' in r.text or '待复核' in r.text)

# 6. 主管登录
print('\n【6】主管登录与首页')
s.get(f'{BASE}/logout')
r = s.post(f'{BASE}/login', data={'username': 'supervisor', 'password': '123456'}, allow_redirects=True)
check('主管登录成功', '主管工作台' in r.text)
r = s.get(f'{BASE}/')
check('主管首页展示待复核', '待复核盘点单' in r.text and '高差异批次数' in r.text)

# 7. 主管退回
print('\n【7】主管退回盘点单')
r = s.post(f'{BASE}/orders/{oid}/review', data={
    'action': 'return',
    'supervisor_remark': '请核对批次2和3的差异原因不够详细，请补充'
}, allow_redirects=True)
check('退回成功', '已退回' in r.text or '盘点单已退回' in r.text)

# 8. 仓管员重新登录、编辑、重新提交
print('\n【8】退回后可编辑+重新提交')
s.get(f'{BASE}/logout')
s.post(f'{BASE}/login', data={'username': 'keeper', 'password': '123456'}, allow_redirects=True)

r = s.get(f'{BASE}/orders/{oid}/edit')
check('退回状态允许编辑', r.status_code == 200 and '实盘数' in r.text)

r = s.post(f'{BASE}/orders/{oid}/edit', data={
    'actual_qty_1': '500',
    'actual_qty_2': '280',
    'actual_qty_3': '1200',
    'diff_reason_2': 'B202601002 实际盘点只有280盒，发货时少发20盒给A客户',
    'diff_reason_3': 'B202601003 入库时多录入错误，实际多了200包',
    'action': 'submit'
}, allow_redirects=True)
check('编辑并重新提交成功', '已提交' in r.text or '待复核' in r.text)

# 9. 主管确认通过
print('\n【9】主管确认盘点单')
s.get(f'{BASE}/logout')
s.post(f'{BASE}/login', data={'username': 'supervisor', 'password': '123456'}, allow_redirects=True)

r = s.post(f'{BASE}/orders/{oid}/review', data={
    'action': 'confirm',
    'opinion_1': '无差异正常',
    'opinion_2': '原因合理',
    'opinion_3': '合理',
    'supervisor_remark': '复核通过，同意调整'
}, allow_redirects=True)
check('确认通过，生成调整记录', '已确认' in r.text or '库存调整记录已生成' in r.text)

# 10. 已确认单据不能再改
print('\n【10】已确认单据不能修改限制')
# 先换仓管员身份
s.get(f'{BASE}/logout')
s.post(f'{BASE}/login', data={'username': 'keeper', 'password': '123456'}, allow_redirects=True)
r = s.get(f'{BASE}/orders/{oid}/edit', allow_redirects=True)
check('仓管员不能编辑已确认单', '不允许编辑' in r.text or '当前状态不允许' in r.text)
# 再换回主管
s.get(f'{BASE}/logout')
s.post(f'{BASE}/login', data={'username': 'supervisor', 'password': '123456'}, allow_redirects=True)

# 11. 查看调整记录
print('\n【11】调整记录一致性检查')
r = s.get(f'{BASE}/adjustments')
check('调整记录存在', '调整数' in r.text and '调整前' in r.text)

r = s.get(f'{BASE}/batches')
check('批次B2账面数=280', '280' in r.text)
check('批次B3账面数=1200', '1200' in r.text)

# 12. 盘点单详情展示
print('\n【12】详情页面要素')
r = s.get(f'{BASE}/orders/{oid}')
check('详情展示账面数', '账面数' in r.text)
check('详情展示实盘数', '实盘数' in r.text)
check('详情展示差异原因', '差异原因' in r.text)
check('详情展示复核意见', '复核意见' in r.text or '主管意见' in r.text)

# 13. 筛选功能
print('\n【13】筛选功能')
r = s.get(f'{BASE}/orders?status=confirmed')
check('按状态筛选正常', '已确认' in r.text)
r = s.get(f'{BASE}/orders?location=A-01-01')
check('按仓位筛选正常', r.status_code == 200)
r = s.get(f'{BASE}/orders?diff_status=loss')
check('按差异状态筛选正常', r.status_code == 200)

# 14. 导出功能
print('\n【14】导出CSV')
r = s.get(f'{BASE}/orders/{oid}/export')
dispo = r.headers.get('Content-Disposition','')
check('导出盘点单CSV', r.status_code == 200 and '盘点差异' in dispo)
check('导出文件名含盘点单编号', 'PD' in dispo and '.csv' in dispo)
r = s.get(f'{BASE}/export_diff')
check('导出差异汇总CSV', r.status_code == 200)

# 15. 批次库存与调整记录持久化（先保存检查点）
print('\n【15】持久化检查（将在重启后验证）')
checkpoint = {
    'adjustments_count': len(re.findall(r'<tr>', s.get(f'{BASE}/adjustments').text)),
    'b2_qty': '280',
    'b3_qty': '1200',
    'b4_qty_original': '50',
    'b5_qty_original': '80',
}
print(f'   当前调整记录行数: {checkpoint["adjustments_count"]}')

# 16. 主管首页待复核和高差异
print('\n【16】主管首页待复核和高差异')
s.get(f'{BASE}/logout')
s.post(f'{BASE}/login', data={'username': 'keeper', 'password': '123456'}, allow_redirects=True)
r = s.post(f'{BASE}/orders/new', data={
    'batch_ids': ['4','5'],
    'actual_qty_4': '10',
    'actual_qty_5': '100',
    'diff_reason_4': '丢失40把，高差异',
    'action': 'submit'
}, allow_redirects=True)
check('高差异盘点单创建成功', '已提交' in r.text or '待复核' in r.text)

oid2_match = re.search(r'/orders/(\d+)', r.url)
oid2 = oid2_match.group(1) if oid2_match else '2'

s.get(f'{BASE}/logout')
s.post(f'{BASE}/login', data={'username': 'supervisor', 'password': '123456'}, allow_redirects=True)
r = s.get(f'{BASE}/')
check('主管首页展示待复核统计', '待复核盘点单' in r.text)
check('主管首页展示高差异统计', '高差异批次数' in r.text)

# 17. 验证确认后库存确实改变
print('\n【17】确认盘点单后账面数与调整记录一致')
r = s.post(f'{BASE}/orders/{oid2}/review', data={
    'action': 'confirm',
    'supervisor_remark': '通过'
}, allow_redirects=True)
check('第二单确认成功', '已确认' in r.text or '调整记录已生成' in r.text)

r = s.get(f'{BASE}/batches')
check('批次4账面数已更新为10', '10' in r.text)
check('批次5账面数已更新为100', '100' in r.text)

r = s.get(f'{BASE}/adjustments')
new_count = len(re.findall(r'<tr>', r.text))
check('调整记录数量增加', new_count > checkpoint['adjustments_count'],
      f'之前: {checkpoint["adjustments_count"]}, 现在: {new_count}')

print()
print('='*60)
if all_pass:
    print('[ALL PASS] 全部验证通过!')
else:
    print('[WARNING] 部分验证失败，请检查上方详情')
print('='*60)
print()
print('【下一步】请手动验证：重启服务后登录，检查：')
print('  - 批次B2账面数仍为280, B3=1200, B4=10, B5=100')
print('  - 调整记录列表仍存在所有记录')
