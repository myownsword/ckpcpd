import subprocess
import sys

result = subprocess.run(
    [sys.executable, 'test_system.py'],
    cwd=r'e:\jianzhiworkspace\ckpcpd',
    capture_output=True,
    text=True,
    encoding='utf-8',
    errors='replace'
)
with open('test_output.log', 'w', encoding='utf-8') as f:
    f.write('=== STDOUT ===\n')
    f.write(result.stdout)
    f.write('\n=== STDERR ===\n')
    f.write(result.stderr)
    f.write(f'\n=== EXIT CODE: {result.returncode} ===\n')
print('Done')
