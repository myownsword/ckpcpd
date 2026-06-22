import sys
import io

with open('test_output.log', 'w', encoding='utf-8') as f:
    old_stdout = sys.stdout
    old_stderr = sys.stderr
    sys.stdout = f
    sys.stderr = f
    try:
        exec(open('test_system.py', encoding='utf-8').read())
    finally:
        sys.stdout = old_stdout
        sys.stderr = old_stderr

print('Done. See test_output.log')
