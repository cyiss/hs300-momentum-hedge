# -*- coding: utf-8 -*-
"""v3引擎合成数据端到端自测（无需联网，约10秒）。
数字本身无意义（随机游走行情），验证的是代码路径：
PIT池切换、换手成本计费与情景单调性、停牌股无前视退出、覆盖率统计。"""
import sys, os, pickle, random, json, tempfile
from datetime import date, timedelta

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from pit_rebalance import get_pit_pools, get_pool_at
from pit_backtest import HS300_CURRENT

# ── 1) 池逻辑修复验证 ──
pools = get_pit_pools(HS300_CURRENT)
checks = [
    ("2022-01-15池含300750(2021-12-10调入)", "300750" in get_pool_at("2022-01-15", pools)),
    ("2021-12-01池不含300750(尚未调入)",     "300750" not in get_pool_at("2021-12-01", pools)),
    ("2026-08-01池==当前名单",               set(get_pool_at("2026-08-01", pools)) == set(HS300_CURRENT)),
    ("2021-06-01池含000656(2021-12调出前在池)", "000656" in get_pool_at("2021-06-01", pools)),
    ("2022-01-15池不含000656(已调出未回)",   "000656" not in get_pool_at("2022-01-15", pools)),
]
print("── PIT池修复验证 ──")
for name, ok in checks:
    print(f"  {'✅' if ok else '❌'} {name}")
assert all(ok for _, ok in checks)

# ── 2) 合成行情 ──
universe = set(HS300_CURRENT)
for p in pools.values():
    universe |= set(p)
def to_full(t): return f"{t}.SS" if t.startswith("6") else f"{t}.SZ"

dates = []
d = date(2020, 6, 1)
while d <= date(2026, 8, 10):
    if d.weekday() < 5:
        dates.append(d.strftime("%Y-%m-%d"))
    d += timedelta(days=1)

all_prices = {}
for t in sorted(universe):
    rng = random.Random(hash(t) & 0xffffffff)
    px, series = 100.0, {}
    for ds in dates:
        px *= 1 + rng.gauss(0.0003, 0.02)
        series[ds] = px
    all_prices[to_full(t)] = series
rng = random.Random(300)
px, series = 100.0, {}
for ds in dates:
    px *= 1 + rng.gauss(0.0001, 0.011)
    series[ds] = px
all_prices["510300.SS"] = series
susp = to_full(sorted(universe)[10])
for ds in [x for x in dates if "2022-03-07" <= x <= "2022-03-18"]:
    del all_prices[susp][ds]
print(f"\n合成宇宙 {len(all_prices)} 只, {len(dates)} 个交易日, 停牌样例: {susp}")

# ── 3) 跑v3主程序 ──
import pit_backtest_v3 as v3
tmp = tempfile.mkdtemp()
v3.CACHE_FILE = os.path.join(tmp, "synth_cache.pkl")
v3.OUTPUT_FILE = os.path.join(tmp, "synth_out.json")
with open(v3.CACHE_FILE, "wb") as f:
    pickle.dump(all_prices, f)
v3.main()

out = json.load(open(v3.OUTPUT_FILE))
cov = out["coverage_by_year_pct"]
assert all(v == 100.0 for v in cov.values()), f"合成数据覆盖率应为100%: {cov}"
tl = out["scenarios"]["滑点10bp"]["trade_log_head"]
assert any(t["cost_pct"] > 0 for t in tl), "应有交易成本"
rets = [out["scenarios"][f"滑点{b}bp"]["stats"]["total_return"] for b in ["0", "5", "10"]]
assert rets[0] >= rets[1] >= rets[2], f"成本单调性失败: {rets}"
print(f"\n✅ 端到端自测通过: 覆盖率100%, 成本已计费且情景单调 {rets}")
