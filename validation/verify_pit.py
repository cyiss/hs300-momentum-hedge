# -*- coding: utf-8 -*-
"""检验 PIT 股票池逻辑与调样数据质量"""
import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from pit_rebalance import get_pit_pools, get_pool_at, REBALANCE_HISTORY
from pit_backtest import HS300_CURRENT

print(f"HS300_CURRENT 数量: {len(HS300_CURRENT)} (应为300)")
print(f"去重后: {len(set(HS300_CURRENT))}")

pools = get_pit_pools(HS300_CURRENT)
print("\n各时点池大小(重构应≈300):")
for k in sorted(pools):
    print(f"  {k}: {len(pools[k])} 只")

# 关键bug检查: pools[d] 存的是 d 调样【前】还是【后】的名单?
# 300750(宁德时代)按本仓库数据于2021-12-10调入
p = pools["2021-12-10"]
print(f"\npools['2021-12-10'] 含宁德时代300750? {'300750' in p}  → 说明存的是调样{'后' if '300750' in p else '前'}名单")
# get_pool_at 在调样生效后的日期返回哪个池?
for q in ["2022-01-15", "2022-03-01", "2022-06-09"]:
    pool_q = get_pool_at(q, pools)
    print(f"get_pool_at('{q}') 含300750? {'300750' in pool_q}  (正确PIT应为True: 2021-12-10已调入)")
pool_late = get_pool_at("2026-08-01", pools)
# 2026-06-12调入的 002242 等
print(f"get_pool_at('2026-08-01') 含2026-06调入的002242? {'002242' in pool_late}")
print(f"get_pool_at('2026-08-01') == HS300_CURRENT? {set(pool_late)==set(HS300_CURRENT)}")

# 残余幸存者偏差: 各时点池中有多少只不在当前名单(=价格缓存里根本没有,会被静默跳过)
cur = set(HS300_CURRENT)
print("\n残余幸存者偏差(池成员不在当前名单→无价格数据→被跳过):")
for k in sorted(pools):
    missing = [t for t in pools[k] if t not in cur]
    print(f"  {k}: 池 {len(pools[k])} 只, 无价格数据 {len(missing)} 只 ({len(missing)/len(pools[k])*100:.0f}%)")

# 调样数据内部矛盾
print("\nREBALANCE_HISTORY 数据质量:")
for rb in REBALANCE_HISTORY:
    a, r = set(rb["added"]), set(rb["removed"])
    both = a & r
    tag = " [partial/推断]" if rb.get("partial") else ""
    msg = f"  {rb['date']}: 入{len(a)} 出{len(r)}{tag}"
    if both: msg += f"  ⚠ 同日既调入又调出: {sorted(both)}"
    if len(a) != len(r): msg += f"  ⚠ 入出数量不等"
    print(msg)
n_partial = sum(1 for rb in REBALANCE_HISTORY if rb.get("partial"))
print(f"  共{len(REBALANCE_HISTORY)}次调样, 其中{n_partial}次标注为部分推断")

# 调样记录与终点名单的自洽性审计(v3新增)
print("\n调样记录 vs 当前名单 自洽性:")
cur = set(HS300_CURRENT)
stuck, ghost = [], []
for i, rb in enumerate(REBALANCE_HISTORY):
    later_adds, later_rm = set(), set()
    for rb2 in REBALANCE_HISTORY[i+1:]:
        later_adds |= set(rb2["added"]); later_rm |= set(rb2["removed"])
    stuck += [(rb["date"], t) for t in rb["removed"] if t in cur and t not in later_adds]
    ghost += [(rb["date"], t) for t in rb["added"] if t not in cur and t not in later_rm]
print(f"  调出但在当前名单且无再调入记录(逆向重构时永久留池): {len(stuck)} 例")
print(f"  调入但不在当前名单且无再调出记录(逆向重构时永不入池): {len(ghost)} 例")
print("  → 这些缺口来自5次partial调样的漏记, 也是池大小漂移(284~296)的原因")
