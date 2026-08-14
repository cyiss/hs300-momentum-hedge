# -*- coding: utf-8 -*-
import json, math
from datetime import datetime
import os; BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
d = json.load(open(f"{BASE}/backtest_5y_pit.json"))
sv, bv, dates = d["strategy_values"], d["bench_values"], d["nav_dates"]
print("PIT版腿部拆解(仓库自报): 股票腿累计 %+.1f%%, 空头腿累计 %+.1f%%" % (d["stock_cum_pct"], d["hedge_cum_pct"]))
cost = 0.02/52
TO = 0.92  # 实测周换手
yrs = (datetime.strptime(dates[-1],"%Y-%m-%d")-datetime.strptime(dates[0],"%Y-%m-%d")).days/365.25

def scen(fix_short, c_side):
    nav = 100000.0
    for i in range(1, len(sv)):
        s_ret = sv[i]/sv[i-1]-1
        b_ret = bv[i]/bv[i-1]-1
        if fix_short:
            hedge_code = (1/(1+b_ret)-1) - cost
            stock_ret = 2*s_ret - hedge_code
            s_ret = 0.5*stock_ret + 0.5*(-b_ret - cost)
        s_ret -= 0.5 * 2*TO*c_side
        nav *= (1+s_ret)
    tot = nav/100000*100-100
    cagr = (nav/100000)**(1/yrs)*100-100
    return tot, cagr

for label, fs, c in [
    ("README声称(原样)", False, 0),
    ("修正做空口径", True, 0),
    ("修正口径+交易成本单边10bp", True, 0.001),
    ("修正口径+交易成本单边15bp", True, 0.0015),
]:
    t, cg = scen(fs, c)
    print(f"  {label:28s}: 总收益 {t:+.1f}%   CAGR {cg:.1f}%")
