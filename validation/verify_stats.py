# -*- coding: utf-8 -*-
"""从仓库自带的净值序列独立重算所有 README 指标"""
import json, math, statistics
from datetime import datetime

import os; BASE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")

def compute(values, dates):
    weekly = [values[i]/values[i-1]-1 for i in range(1, len(values))]
    total = values[-1]/values[0]-1
    yrs = (datetime.strptime(dates[-1],"%Y-%m-%d")-datetime.strptime(dates[0],"%Y-%m-%d")).days/365.25
    cagr = (values[-1]/values[0])**(1/yrs)-1
    rf_w = 0.025/52
    mean_w, std_w = statistics.mean(weekly), statistics.pstdev(weekly)
    sharpe = (mean_w-rf_w)/std_w*math.sqrt(52)
    # sample-std sharpe for comparison
    sharpe_s = (mean_w-rf_w)/statistics.stdev(weekly)*math.sqrt(52)
    peak, mdd = values[0], 0.0
    for v in values:
        peak = max(peak, v)
        mdd = min(mdd, v/peak-1)
    yl = {}
    for d,v in zip(dates, values): yl[d[:4]] = v
    ys = sorted(yl)
    annual = {}
    prev = values[0]
    for y in ys:
        annual[y] = (yl[y]/prev-1)*100
        prev = yl[y]
    return dict(total=total*100, cagr=cagr*100, sharpe=sharpe, sharpe_sample=sharpe_s,
                mdd=mdd*100, final=values[-1], annual=annual, yrs=yrs, nw=len(weekly))

for fn, label in [("backtest_5y_pit.json","PIT版(README主打)"), ("backtest_5y.json","固定名单v1版")]:
    d = json.load(open(f"{BASE}/{fn}"))
    r = compute(d["strategy_values"], d["nav_dates"])
    b = compute(d["bench_values"], d["nav_dates"])
    print(f"=== {label} ({fn}) ===")
    print(f"  声称: 总收益 {d['total_return']}%  CAGR {d['strategy_cagr']}%  夏普 {d['sharpe']}  回撤 {d['max_drawdown']}%  终值 {d['final_value']}")
    print(f"  重算: 总收益 {r['total']:.1f}%  CAGR {r['cagr']:.1f}%  夏普 {r['sharpe']:.2f} (样本std口径 {r['sharpe_sample']:.2f})  回撤 {r['mdd']:.1f}%  终值 {r['final']:.2f}")
    print(f"  基准声称: {d['bench_return']}% / CAGR {d['bench_cagr']}% / 夏普 {d['bench_sharpe']} / 回撤 {d['bench_max_drawdown']}%")
    print(f"  基准重算: {b['total']:.1f}% / CAGR {b['cagr']:.1f}% / 夏普 {b['sharpe']:.2f} / 回撤 {b['mdd']:.1f}%")
    print(f"  周数 {r['nw']}, 有效年 {r['yrs']:.2f}, 起止 {d['nav_dates'][0]} → {d['nav_dates'][-1]}")
    print("  逐年(重算 vs 声称):")
    for y in sorted(r['annual']):
        claimed = next((x for x in d['yearly'] if x['year'].startswith(y)), None)
        print(f"    {y}: 策略 {r['annual'][y]:+.1f}% (声称 {claimed['strategy'] if claimed else '?'}%)   基准 {b['annual'][y]:+.1f}% (声称 {claimed['hs300'] if claimed else '?'}%)")
    print()
