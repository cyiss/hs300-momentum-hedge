# -*- coding: utf-8 -*-
"""校验 trade_log 与净值序列一致性 + 做空口径偏差量化"""
import json
import os; BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
d = json.load(open(f"{BASE}/backtest_5y.json"))
tl = d["trade_log"]; sv = d["strategy_values"]; bv = d["bench_values"]
print(f"trade_log 条数: {len(tl)} (总调仓 {d['n_trades']})")

# 1) strat_ret = 0.5*stock + 0.5*hedge ?
bad = 0
for t in tl:
    exp = 0.5*t["stock_ret_pct"] + 0.5*t["hedge_ret_pct"]
    if abs(exp - t["strat_ret_pct"]) > 0.011: bad += 1
print(f"1) strat=0.5*stock+0.5*hedge 校验: {len(tl)-bad}/{len(tl)} 通过")

# 2) 净值复利与 trade_log 一致?
bad = 0
for i, t in enumerate(tl):
    nav_ret = (sv[i+1]/sv[i]-1)*100
    if abs(nav_ret - t["strat_ret_pct"]) > 0.011: bad += 1
print(f"2) 净值周收益 vs trade_log: {len(tl)-bad}/{len(tl)} 通过")

# 3) hedge_ret 与 bench_ret 的关系: 代码口径 hedge = 1/(1+b)-1-2%/52, 标准做空 = -b-2%/52
code_ok, std_ok = 0, 0
for t in tl:
    b = t["bench_ret_pct"]/100
    code_h = (1/(1+b)-1 - 0.02/52)*100
    std_h  = (-b - 0.02/52)*100
    if abs(code_h - t["hedge_ret_pct"]) <= 0.011: code_ok += 1
    if abs(std_h - t["hedge_ret_pct"]) <= 0.011: std_ok += 1
print(f"3) 做空口径: 符合'倒数口径'(1/(1+r)-1) {code_ok}/{len(tl)}, 符合标准做空(-r) {std_ok}/{len(tl)}")

# 4) 用全部266周的基准收益量化倒数口径的系统性高估(两个版本都适用)
for fn in ["backtest_5y_pit.json","backtest_5y.json"]:
    dd = json.load(open(f"{BASE}/{fn}"))
    svv, bvv = dd["strategy_values"], dd["bench_values"]
    cost = 0.02/52
    # 反推每周 stock_ret: strat = 0.5*stock + 0.5*hedge_code
    nav_fix = [100000.0]
    for i in range(1, len(svv)):
        s_ret = svv[i]/svv[i-1]-1
        b_ret = bvv[i]/bvv[i-1]-1
        hedge_code = (1/(1+b_ret)-1) - cost
        stock_ret = 2*s_ret - hedge_code
        hedge_std = -b_ret - cost
        nav_fix.append(nav_fix[-1]*(1 + 0.5*stock_ret + 0.5*hedge_std))
    import math
    from datetime import datetime
    yrs = (datetime.strptime(dd["nav_dates"][-1],"%Y-%m-%d")-datetime.strptime(dd["nav_dates"][0],"%Y-%m-%d")).days/365.25
    print(f"\n{fn}:")
    print(f"  原口径(倒数):   总收益 {svv[-1]/svv[0]*100-100:.1f}%  CAGR {(svv[-1]/svv[0])**(1/yrs)*100-100:.1f}%")
    print(f"  标准做空口径:   总收益 {nav_fix[-1]/nav_fix[0]*100-100:.1f}%  CAGR {(nav_fix[-1]/nav_fix[0])**(1/yrs)*100-100:.1f}%")

# 5) 换手率估算(用前100条交易日志)
prev = None; tos = []
for t in tl:
    cur = set(t["selected"])
    if prev is not None and cur:
        tos.append(1 - len(cur & prev)/max(len(cur),1))
    prev = cur
import statistics
print(f"\n5) 周均换手率(前100周, 持仓5只): {statistics.mean(tos)*100:.0f}%  (中位 {statistics.median(tos)*100:.0f}%)")
# 交易成本情景: 单边成本 c, 周换手 T → 周成本 ≈ 2*T*c 作用于股票腿(50%仓位)
to = statistics.mean(tos)
for c in [0.0005, 0.001, 0.002]:
    dd = json.load(open(f"{BASE}/backtest_5y_pit.json"))
    svv, bvv = dd["strategy_values"], dd["bench_values"]
    nav = [100000.0]
    for i in range(1, len(svv)):
        s_ret = svv[i]/svv[i-1]-1
        drag = 0.5 * 2*to*c   # 股票腿双边成本
        nav.append(nav[-1]*(1+s_ret-drag))
    print(f"   PIT版扣股票交易成本 单边{c*10000:.0f}bp: 总收益 {nav[-1]/nav[0]*100-100:.1f}%")
