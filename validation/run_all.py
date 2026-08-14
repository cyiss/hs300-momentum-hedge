# -*- coding: utf-8 -*-
"""一键复现 VALIDATION.md 的全部验证数字（仅依赖仓库自带 JSON，无需联网）"""
import subprocess, sys, os
d = os.path.dirname(os.path.abspath(__file__))
for script in ["verify_stats.py", "verify_tradelog.py", "verify_pit.py", "combined.py"]:
    print("\n" + "="*70 + f"\n>> {script}\n" + "="*70)
    subprocess.run([sys.executable, os.path.join(d, script)], check=True)
