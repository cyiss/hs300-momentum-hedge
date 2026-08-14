# -*- coding: utf-8 -*-
"""
沪深300动量对冲策略 PIT修复版回测 v3.0

在 v2 (pit_backtest.py) 基础上修复验证报告(VALIDATION.md)指出的全部问题：

  1. PIT池滞后bug     — pit_rebalance.get_pit_pools 已修复：每个调仓日用当期
                        真实生效的成分股名单，而非上一期名单。
  2. 幸存者偏差残余   — 拉取数据的股票池 = 所有历史PIT池的并集（含已调出/
                        退市股），而非仅2026年当前名单；并输出各期覆盖率，
                        让残余数据缺口可见而非被静默跳过。
  3. 做空收益口径     — 空头周收益 = -r - 成本，替换原来的 1/(1+r)-1-成本
                        （原口径系统性高估空头腿）。
  4. 股票交易成本     — 按实际换手计费：佣金 0.025%/边 + 印花税(卖出，
                        2023-08-28 前 0.1%/后 0.05%) + 滑点(0/5/10bp 三档情景)。
  5. 前视过滤         — 选股不再要求"下周价格已存在"；持有期退出价用
                        不晚于下调仓日的最后可得价（停牌≈持平）。

数据源：东方财富 K线API(后复权，大陆可直连) 优先，Yahoo Finance 兜底。
首次运行自动拉取并缓存到 bt_price_cache.pkl（增量补缺，不覆盖已有数据）。

用法：python pit_backtest_v3.py   → 输出 backtest_5y_pit_v3.json
"""
import os, json, time, pickle, math, statistics, bisect
from datetime import datetime
import requests

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CACHE_FILE = os.path.join(BASE_DIR, "bt_price_cache.pkl")
OUTPUT_FILE = os.path.join(BASE_DIR, "backtest_5y_pit_v3.json")

from pit_rebalance import get_pit_pools, get_pool_at
from pit_backtest import HS300_CURRENT, NAME_MAP

# ==== 策略参数（与 v2 一致）====
TOP_K = 5
LOOKBACK = 20
MOM_5D = 5
SHORT_COST_YEAR = 0.02       # 做空IF年化成本（滚仓；2021-2024贴水期偏乐观，见输出注记）
RF_ANNUAL = 0.025
START_DATE = "2021-01-01"
END_DATE = "2026-08-06"
BENCH_KEY = "510300.SS"

# ==== 交易成本参数（v3新增）====
COMMISSION = 0.00025                     # 佣金 0.025%/边
STAMP_BEFORE, STAMP_AFTER = 0.001, 0.0005  # 卖出印花税：2023-08-28 降至0.05%
STAMP_CUTOFF = "2023-08-28"
SLIPPAGE_SCENARIOS = [0.0, 0.0005, 0.001]  # 滑点情景：0 / 5bp / 10bp 每边


def to_full(tkr):
    return f"{tkr}.SS" if tkr.startswith("6") else f"{tkr}.SZ"


# ══════════════════════════════════════════════════════════════
#  数据拉取：东方财富(后复权)优先，Yahoo兜底
# ══════════════════════════════════════════════════════════════

def fetch_eastmoney(code, sess, beg="20190101", end="20260810"):
    """东方财富日K(后复权收盘价)。支持已退市代码的历史数据。"""
    mkt = "1" if code.startswith(("5", "6", "9")) else "0"
    url = ("https://push2his.eastmoney.com/api/qt/stock/kline/get"
           f"?secid={mkt}.{code}&klt=101&fqt=2&beg={beg}&end={end}"
           "&fields1=f1,f2,f3&fields2=f51,f53")
    r = sess.get(url, timeout=30)
    data = (r.json() or {}).get("data") or {}
    out = {}
    for line in data.get("klines") or []:
        parts = line.split(",")
        px = float(parts[1])
        if px > 0:
            out[parts[0]] = px
    return out


def fetch_missing(missing_full):
    """逐只拉取缓存中缺失的标的。东财失败时退回Yahoo。"""
    sess = requests.Session()
    sess.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    got, failed = {}, []
    for i, full in enumerate(missing_full):
        code = full.split(".")[0]
        prices = {}
        try:
            prices = fetch_eastmoney(code, sess)
        except Exception:
            pass
        if len(prices) < 20:
            try:
                from backtest import fetch_yahoo_batch
                start_ts = int(datetime(2019, 1, 1).timestamp())
                end_ts = int(datetime(2026, 8, 10).timestamp())
                prices = fetch_yahoo_batch([full], start_ts, end_ts).get(full, {})
            except Exception:
                pass
        if len(prices) >= 20:
            got[full] = prices
            print(f"  [{i+1:3d}/{len(missing_full)}] {full:<12s} OK {len(prices)}条", flush=True)
        else:
            failed.append(full)
            print(f"  [{i+1:3d}/{len(missing_full)}] {full:<12s} 无数据", flush=True)
        time.sleep(0.15)
    return got, failed


def load_prices():
    """缓存 + 增量补缺。需要的池 = 所有历史PIT池的并集 + 当前名单 + 基准。"""
    pools = get_pit_pools(HS300_CURRENT)
    universe = set(HS300_CURRENT)
    for pool in pools.values():
        universe |= set(pool)
    needed = sorted(to_full(t) for t in universe) + [BENCH_KEY]
    print(f"完整PIT宇宙: {len(universe)} 只个股 (当前名单300只 + 历史调出 {len(universe)-300} 只)")

    data = {}
    if os.path.exists(CACHE_FILE):
        with open(CACHE_FILE, "rb") as f:
            data = pickle.load(f)
        print(f"缓存已有 {len(data)} 只标的")

    missing = [t for t in needed if t not in data]
    if missing:
        print(f"拉取缺失的 {len(missing)} 只标的...")
        got, failed = fetch_missing(missing)
        data.update(got)
        if got:
            with open(CACHE_FILE, "wb") as f:
                pickle.dump(data, f)
            print(f"缓存已更新 → {len(data)} 只")
        if failed:
            print(f"⚠ {len(failed)} 只无法获得数据(多为早年退市股), 覆盖率报告中会体现:")
            print("   " + " ".join(failed))
    if BENCH_KEY not in data:
        raise RuntimeError(f"基准 {BENCH_KEY} 数据缺失，无法回测")
    return data, pools


# ══════════════════════════════════════════════════════════════
#  回测引擎（修复 3/4/5）
# ══════════════════════════════════════════════════════════════

def run_backtest(all_prices, pools, slippage):
    hedge = all_prices[BENCH_KEY]
    all_dates = [d for d in sorted(hedge) if START_DATE <= d <= END_DATE]
    if len(all_dates) < LOOKBACK + MOM_5D + 1:
        raise RuntimeError("基准交易日不足")

    # 每只标的的有效交易日历（升序，仅保留正价格）
    cal = {full: sorted(d for d, p in px.items() if p and p > 0)
           for full, px in all_prices.items()}

    rebal = list(range(LOOKBACK, len(all_dates) - MOM_5D, MOM_5D))
    short_cost_w = SHORT_COST_YEAR / 52

    strat_val, bench_val = 100000.0, 100000.0
    strat_vals, bench_vals = [strat_val], [bench_val]
    nav_dates = [all_dates[rebal[0]]]
    prev_sel = set()
    coverage, trade_log = [], []

    for idx in rebal:
        cd, nd = all_dates[idx], all_dates[idx + MOM_5D]
        pool = get_pool_at(cd, pools)

        # ── 选股：只用 cd 及之前的数据（无前视）──
        cands, n_data = [], 0
        for tkr in pool:
            full = to_full(tkr)
            px = all_prices.get(full)
            if not px:
                continue
            n_data += 1
            sd = cal[full]
            si = bisect.bisect_left(sd, cd)
            if si >= len(sd) or sd[si] != cd:   # cd当日停牌/无数据 → 不可交易
                continue
            if si < LOOKBACK:
                continue
            if px[cd] / px[sd[si - LOOKBACK]] - 1 <= 0:   # 20日动量过滤
                continue
            mom5 = px[cd] / px[sd[si - MOM_5D]] - 1
            cands.append((mom5, tkr, full))

        cands.sort(key=lambda x: (-x[0], x[1]))
        sel = cands[:TOP_K]
        selset = {t for _, t, _ in sel}
        coverage.append({"date": cd, "pool": len(pool), "with_data": n_data,
                         "candidates": len(cands)})

        # ── 持有期收益：退出价=不晚于nd的最后可得价（停牌≈持平，无前视）──
        rets = []
        for _, tkr, full in sel:
            px, sd = all_prices[full], cal[full]
            j = bisect.bisect_right(sd, nd) - 1
            rets.append(px[sd[j]] / px[cd] - 1)
        stock_ret = sum(rets) / len(rets) if rets else 0.0

        # ── 交易成本：按实际换手计费 ──
        stamp = STAMP_BEFORE if cd < STAMP_CUTOFF else STAMP_AFTER
        buy_frac = len(selset - prev_sel) / max(len(selset), 1) if selset else 0.0
        sell_frac = len(prev_sel - selset) / max(len(prev_sel), 1) if prev_sel else 0.0
        cost_frac = buy_frac * (COMMISSION + slippage) + sell_frac * (COMMISSION + slippage + stamp)
        stock_ret -= cost_frac

        # ── 空头腿：标准做空收益 -r - 成本 ──
        b_ret = hedge[nd] / hedge[cd] - 1
        hedge_ret = -b_ret - short_cost_w

        strat_ret = 0.5 * stock_ret + 0.5 * hedge_ret
        strat_val *= (1 + strat_ret)
        bench_val *= (1 + b_ret)
        strat_vals.append(strat_val)
        bench_vals.append(bench_val)
        nav_dates.append(nd)
        trade_log.append({"date": cd, "selected": sorted(selset),
                          "names": [NAME_MAP.get(t, t) for t in sorted(selset)],
                          "stock_ret_pct": round(stock_ret * 100, 2),
                          "cost_pct": round(cost_frac * 100, 3),
                          "hedge_ret_pct": round(hedge_ret * 100, 2),
                          "strat_ret_pct": round(strat_ret * 100, 2)})
        prev_sel = selset

    return strat_vals, bench_vals, nav_dates, coverage, trade_log


def compute_stats(values, dates):
    n = len(values)
    if n < 2:
        return {}
    weekly = [values[i] / values[i-1] - 1 for i in range(1, n)]
    total_yrs = (datetime.strptime(dates[-1], "%Y-%m-%d")
                 - datetime.strptime(dates[0], "%Y-%m-%d")).days / 365.25
    cagr = (values[-1] / values[0]) ** (1 / total_yrs) - 1 if total_yrs > 0 else 0
    mean_w, std_w = statistics.mean(weekly), statistics.pstdev(weekly)
    sharpe = (mean_w - RF_ANNUAL / 52) / std_w * math.sqrt(52) if std_w > 0 else 0
    peak, max_dd = values[0], 0.0
    for v in values:
        peak = max(peak, v)
        max_dd = min(max_dd, v / peak - 1)
    year_last = {}
    for d, v in zip(dates, values):
        year_last[int(d[:4])] = v
    annual, prev = [], values[0]
    for yr in sorted(year_last):
        annual.append({"year": str(yr) if yr < 2026 else f"{yr}(至8月)",
                       "return": round((year_last[yr] / prev - 1) * 100, 1)})
        prev = year_last[yr]
    return {"total_return": round((values[-1] / values[0] - 1) * 100, 1),
            "final_value": round(values[-1], 2),
            "cagr": round(cagr * 100, 1), "sharpe": round(sharpe, 2),
            "max_drawdown": round(max_dd * 100, 1), "annual_list": annual,
            "n_weeks": len(weekly), "total_years": round(total_yrs, 2)}


def main():
    print("=" * 64)
    print("  沪深300 动量对冲策略  PIT修复版回测  v3.0")
    print("=" * 64)
    all_prices, pools = load_prices()

    scenarios = {}
    bench_stats = None
    for slip in SLIPPAGE_SCENARIOS:
        label = f"滑点{slip*10000:.0f}bp"
        sv, bv, nav_dates, coverage, tlog = run_backtest(all_prices, pools, slip)
        s, b = compute_stats(sv, nav_dates), compute_stats(bv, nav_dates)
        bench_stats = b
        scenarios[label] = {"slippage_bp": slip * 10000, "stats": s,
                            "strategy_values": [round(v, 2) for v in sv],
                            "nav_dates": nav_dates,
                            "trade_log_head": tlog[:60]}
        if slip == SLIPPAGE_SCENARIOS[0]:
            scenarios["_bench"] = {"stats": b,
                                   "bench_values": [round(v, 2) for v in bv]}
            scenarios["_coverage"] = coverage

    # 覆盖率年度汇总
    cov_by_year = {}
    for c in scenarios["_coverage"]:
        cov_by_year.setdefault(c["date"][:4], []).append(c["with_data"] / c["pool"])
    cov_summary = {y: round(statistics.mean(v) * 100, 1) for y, v in sorted(cov_by_year.items())}

    print("\n  ── 结果对比 ──")
    print(f"  README v2 声称        : 总收益 +134.9%  CAGR 16.8%  夏普 0.85  回撤 -18.9%")
    for label in [f"滑点{s*10000:.0f}bp" for s in SLIPPAGE_SCENARIOS]:
        st = scenarios[label]["stats"]
        print(f"  v3修复版 {label:10s}: 总收益 {st['total_return']:+7.1f}%  CAGR {st['cagr']:4.1f}%  "
              f"夏普 {st['sharpe']:5.2f}  回撤 {st['max_drawdown']:.1f}%")
    b = bench_stats
    print(f"  沪深300ETF对照        : 总收益 {b['total_return']:+7.1f}%  CAGR {b['cagr']:4.1f}%  "
          f"夏普 {b['sharpe']:5.2f}  回撤 {b['max_drawdown']:.1f}%")
    print(f"\n  数据覆盖率(池成员有价格数据的比例, 年均): {cov_summary}")

    mid = scenarios[f"滑点{SLIPPAGE_SCENARIOS[1]*10000:.0f}bp"]["stats"]
    print("\n  逐年(滑点5bp情景 vs 基准):")
    for se in mid["annual_list"]:
        be = next((x for x in b["annual_list"] if x["year"] == se["year"]), {})
        print(f"    {se['year']:12s} 策略 {se['return']:>6.1f}%   沪深300 {be.get('return', 0):>6.1f}%")

    output = {
        "method": "v3修复版PIT · 50%个股/50%做空IF(-r口径) · 周频 · 含交易成本 · 无前视",
        "period": f"{START_DATE} → {END_DATE}",
        "fixes": [
            "PIT池滞后一期bug已修复(pit_rebalance.get_pit_pools)",
            "数据宇宙=历史PIT池并集(含已调出股), 残余缺口见coverage",
            "做空周收益=-r-2%/52(替换倒数口径)",
            "交易成本: 佣金2.5bp/边+印花税(卖)+滑点三档, 按实际换手计费",
            "选股不使用下周价格(去前视); 停牌股退出按最后可得价",
        ],
        "caveats": [
            "调样名单仍含推断成分(pit_rebalance 5/10次为partial), 需按公告核实",
            "2%做空成本在2021-2024 IF贴水期偏乐观",
            "覆盖率<100%的部分仍构成残余幸存者偏差(方向: 高估)",
        ],
        "coverage_by_year_pct": cov_summary,
        "scenarios": {k: v for k, v in scenarios.items() if not k.startswith("_")},
        "bench": scenarios["_bench"],
        "coverage": scenarios["_coverage"],
    }
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(f"\n  输出 → {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
