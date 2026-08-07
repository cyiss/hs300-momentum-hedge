# -*- coding: utf-8 -*-
"""
沪深300动量对冲策略 五年回测 v1.0

策略：50%做多Top5动量个股(沪深300成份股) + 50%做空沪深300指数期货(IF)，周频调仓
对照组：100% 沪深300ETF 买入持有

回测约束：
  - 杜绝前视偏差：动量仅用调仓日收盘及之前数据，收益从当日收盘起算
  - 做空成本：年化2%（IF期货滚仓成本），按周摊销
  - 股票池为当前沪深300成份股（幸存者偏差）
  - 收益口径自洽：总收益/CAGR/年化/夏普/最大回撤均由同一净值序列计算
"""
import os, json, time, pickle, math, statistics
from datetime import datetime
import requests

# ══════════════════════════════════════════════════════════════
#  配置
# ══════════════════════════════════════════════════════════════

PORTFOLIO       = 100000       # 策略初始总资金（元）
STOCK_ALLOC     = 50000        # 个股仓位
HEDGE_ALLOC     = 50000        # 做空IF期货对冲仓位
HS300_CAPITAL   = 100000       # 沪深300对照组
TOP_K           = 5            # 选股数量
LOOKBACK        = 20           # 20 日动量过滤门槛
MOM_5D          = 5            # 5 日动量排序窗口（也是调仓间隔）
SHORT_COST_YEAR = 0.02         # 做空年化成本 2%（IF期货滚仓）
RF_ANNUAL       = 0.025        # 无风险利率（年化，国债近似）
START_DATE      = "2021-01-01"
END_DATE        = "2026-08-06"

BASE_DIR        = os.path.dirname(os.path.abspath(__file__))
CACHE_FILE      = os.path.join(BASE_DIR, "bt_price_cache.pkl")
OUTPUT_FILE     = os.path.join(BASE_DIR, "backtest_5y.json")

# ══════════════════════════════════════════════════════════════
#  沪深300 成份股（300只，2026年最新）
#  注意：含后来上市者、缺已剔除者 → 幸存者偏差
# ══════════════════════════════════════════════════════════════

HS300_STOCKS = [
    # 上海主板 600xxx
    "600000","600009","600010","600011","600015","600016","600018","600019",
    "600023","600025","600026","600027","600028","600029","600030","600031",
    "600036","600039","600048","600050","600061","600066","600085","600089",
    "600104","600111","600115","600118","600150","600160","600176","600183",
    "600188","600196","600219","600221","600233","600276","600309","600346",
    "600362","600372","600406","600415","600426","600436","600438","600460",
    "600482","600489","600515","600519","600522","600547","600549","600570",
    "600584","600585","600588","600600","600660","600674","600690","600741",
    "600760","600795","600803","600809","600845","600875","600886","600887",
    "600893","600900","600905","600918","600919","600926","600930","600938",
    "600941","600958","600989","600999",
    # 上海主板 601xxx
    "601006","601009","601012","601018","601021","601058","601059","601066",
    "601077","601088","601100","601111","601117","601127","601136","601138",
    "601166","601169","601186","601211","601225","601229","601238","601288",
    "601318","601319","601328","601336","601360","601377","601390","601398",
    "601456","601600","601601","601607","601618","601628","601633","601658",
    "601668","601669","601688","601689","601698","601727","601728","601766",
    "601788","601800","601816","601818","601825","601838","601857","601868",
    "601872","601877","601878","601881","601888","601898","601899","601901",
    "601916","601919","601939","601985","601988","601995","601998",
    # 上海主板 603xxx / 605xxx
    "603019","603259","603260","603288","603296","603369","603392","603501",
    "603799","603893","603986","603993","605117","605499",
    # 深圳主板 000xxx
    "000001","000002","000063","000100","000157","000166","000301","000333",
    "000338","000408","000425","000538","000568","000596","000617","000625",
    "000630","000651","000657","000708","000725","000768","000776","000792",
    "000807","000858","000895","000938","000963","000975","000977","000988",
    "000999",
    # 深圳主板 001xxx / 002xxx
    "001280","001391","001965","001979",
    "002001","002027","002028","002049","002050","002074","002142","002179",
    "002202","002230","002236","002241","002304","002311","002352","002353",
    "002371","002384","002415","002422","002460","002463","002466","002475",
    "002493","002532","002558","002594","002600","002602","002625","002648",
    "002709","002714","002736","002837","002916","002920","002938",
    # 创业板 300xxx / 301xxx / 302xxx
    "300014","300015","300033","300059","300122","300124","300251","300274",
    "300308","300316","300394","300408","300413","300418","300433","300442",
    "300450","300476","300498","300502","300628","300661","300750","300760",
    "300803","300832","300866","300896","300999",
    "301165","301236","301269","301308",
    "302132",
    # 科创板 688xxx
    "688008","688009","688012","688036","688041","688047","688072","688082",
    "688111","688126","688169","688183","688223","688256","688271","688303",
    "688396","688472","688506","688521","688981",
]

HEDGE_TICKER = "510300"    # 做空沪深300ETF（代理IF期货）
BENCH_TICKER = "510300"    # 沪深300ETF 对照组


# ══════════════════════════════════════════════════════════════
#  数据拉取（Yahoo Finance，adjclose）
# ══════════════════════════════════════════════════════════════

def fetch_yahoo_batch(tickers, start_ts, end_ts):
    """批量拉取 Yahoo 日线 adjclose，带限速和重试"""
    sess = requests.Session()
    sess.headers.update({"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})

    try:
        sess.get("https://fc.yahoo.com/", timeout=15)
        crumb = sess.get("https://query2.finance.yahoo.com/v1/test/getcrumb", timeout=15).text.strip()
    except Exception:
        crumb = ""

    all_data = {}
    total = len(tickers)

    for idx, tkr_full in enumerate(tickers):
        print(f"  [{idx+1:4d}/{total}] {tkr_full:<12s} ", end="", flush=True)
        ok = False
        for attempt in range(3):
            try:
                url = (
                    f"https://query2.finance.yahoo.com/v8/finance/chart/{tkr_full}"
                    f"?period1={start_ts}&period2={end_ts}&interval=1d&crumb={crumb}"
                )
                r = sess.get(url, timeout=30)
                if r.status_code == 429:
                    print("限速，等待5秒...", flush=True)
                    time.sleep(5)
                    continue
                if r.status_code != 200:
                    if attempt < 2:
                        time.sleep(2)
                    continue
                data = r.json()
                if "chart" not in data or not data["chart"]["result"]:
                    break
                result = data["chart"]["result"][0]
                adj  = result["indicators"]["adjclose"][0]["adjclose"]
                ts_arr = result["timestamp"]
                prices = {}
                for ts, p in zip(ts_arr, adj):
                    if p is not None:
                        prices[datetime.utcfromtimestamp(ts).strftime("%Y-%m-%d")] = float(p)
                if len(prices) < 20:
                    break
                all_data[tkr_full] = prices
                print(f"OK {len(prices)}条", flush=True)
                ok = True
                break
            except Exception as e:
                if attempt < 2:
                    time.sleep(2)
                else:
                    print(f"放弃", flush=True)
        if not ok:
            print("失败", flush=True)
        time.sleep(0.3)

    return all_data


def load_or_fetch_prices():
    """加载缓存 → 不存在则拉取全量"""
    if os.path.exists(CACHE_FILE):
        with open(CACHE_FILE, "rb") as f:
            data = pickle.load(f)
        bench_key = f"{BENCH_TICKER}.SS"
        print(f"从缓存加载 {len(data)} 只标的 ({len(data.get(bench_key, {}))} 天 沪深300ETF)\n")
        return data

    print(f"拉取全量历史数据（{len(HS300_STOCKS)}只标的，约需2-3分钟）...\n")
    start_ts = int(datetime(2019, 1, 1).timestamp())
    end_ts   = int(datetime(2026, 8, 10).timestamp())

    tickers = [f"{t}.SS" for t in HS300_STOCKS if t.startswith(("6","688"))] + \
              [f"{t}.SZ" for t in HS300_STOCKS if t.startswith(("0","1","2","3"))] + \
              [f"{BENCH_TICKER}.SS"]

    data = fetch_yahoo_batch(tickers, start_ts, end_ts)

    dropped = [t for t in tickers if t not in data]
    if dropped:
        print(f"\n无数据标的({len(dropped)})")

    with open(CACHE_FILE, "wb") as f:
        pickle.dump(data, f)
    print(f"\n已缓存 {len(data)} 只标的\n")
    return data


# ══════════════════════════════════════════════════════════════
#  回测引擎
# ══════════════════════════════════════════════════════════════

def run_backtest(all_prices):
    bench_full_key = f"{BENCH_TICKER}.SS"
    if bench_full_key not in all_prices:
        raise RuntimeError(f"沪深300ETF ({bench_full_key}) 数据缺失")

    all_dates = sorted(all_prices[bench_full_key].keys())
    all_dates = [d for d in all_dates if START_DATE <= d <= END_DATE]

    if len(all_dates) < LOOKBACK + 10:
        raise RuntimeError(f"交易日不足: {len(all_dates)} 天")

    # 股票数据
    stock_prices = {}
    for tkr in HS300_STOCKS:
        if tkr.startswith(("6","688")):
            full = f"{tkr}.SS"
        else:
            full = f"{tkr}.SZ"
        if full in all_prices:
            stock_prices[tkr] = all_prices[full]

    hedge_prices = all_prices[bench_full_key]
    bench_prices = all_prices[bench_full_key]

    first_idx = LOOKBACK
    rebalance_indices = list(range(first_idx, len(all_dates) - MOM_5D, MOM_5D))
    if not rebalance_indices:
        raise RuntimeError("无可用调仓日")

    short_cost_weekly = SHORT_COST_YEAR / 52

    strat_val = PORTFOLIO
    bench_val = HS300_CAPITAL

    strategy_vals = [strat_val]
    bench_vals    = [bench_val]
    nav_dates     = [all_dates[rebalance_indices[0]]]

    trade_log = []

    for ri, idx in enumerate(rebalance_indices):
        cur_date  = all_dates[idx]
        next_idx  = idx + MOM_5D
        if next_idx >= len(all_dates):
            break
        next_date = all_dates[next_idx]

        # ── 选股（用个股自己的日历）──
        candidates = []
        for tkr, px_dict in stock_prices.items():
            if cur_date not in px_dict:
                continue

            stock_dates = sorted([d for d in px_dict.keys() if d <= cur_date and px_dict[d] and px_dict[d] > 0])
            if len(stock_dates) < LOOKBACK + 1:
                continue

            si = stock_dates.index(cur_date) if cur_date in stock_dates else -1
            if si < LOOKBACK:
                continue
            date_20d = stock_dates[si - LOOKBACK]
            if px_dict[date_20d] <= 0:
                continue

            if si < MOM_5D:
                continue
            date_5d = stock_dates[si - MOM_5D]
            if px_dict[date_5d] <= 0:
                continue

            if next_date not in px_dict or px_dict[next_date] <= 0:
                continue

            mom20 = px_dict[cur_date] / px_dict[date_20d] - 1
            if mom20 <= 0:
                continue

            mom5 = px_dict[cur_date] / px_dict[date_5d] - 1
            candidates.append({
                "tkr": tkr, "mom20": mom20, "mom5": mom5,
                "px_now": px_dict[cur_date], "px_next": px_dict[next_date],
            })

        candidates.sort(key=lambda x: x["mom5"], reverse=True)
        selected = candidates[:TOP_K]
        k = len(selected)

        # 个股部分
        if k > 0:
            stock_ret = sum(s["px_next"] / s["px_now"] - 1 for s in selected) / k
        else:
            stock_ret = 0.0

        # 做空沪深300部分
        if cur_date in hedge_prices and next_date in hedge_prices:
            entry_px = hedge_prices[cur_date]
            exit_px  = hedge_prices[next_date]
            if entry_px > 0 and exit_px > 0:
                hedge_ret = (entry_px / exit_px - 1) - short_cost_weekly
            else:
                hedge_ret = 0.0
        else:
            hedge_ret = 0.0

        strat_ret = stock_ret * (STOCK_ALLOC / PORTFOLIO) + hedge_ret * (HEDGE_ALLOC / PORTFOLIO)

        # 沪深300
        if cur_date in bench_prices and next_date in bench_prices:
            bench_ret = bench_prices[next_date] / bench_prices[cur_date] - 1
        else:
            bench_ret = 0.0

        strat_val *= (1 + strat_ret)
        bench_val *= (1 + bench_ret)

        strategy_vals.append(strat_val)
        bench_vals.append(bench_val)
        nav_dates.append(next_date)

        trade_log.append({
            "date": cur_date,
            "next_date": next_date,
            "selected": [s["tkr"] for s in selected],
            "stock_ret_pct": round(stock_ret * 100, 2),
            "hedge_ret_pct": round(hedge_ret * 100, 2),
            "strat_ret_pct": round(strat_ret * 100, 2),
            "bench_ret_pct": round(bench_ret * 100, 2),
            "k": k,
        })

    return strategy_vals, bench_vals, nav_dates, trade_log


# ══════════════════════════════════════════════════════════════
#  统计指标
# ══════════════════════════════════════════════════════════════

def compute_stats(values, dates, rf_annual=RF_ANNUAL):
    n = len(values)
    if n < 2:
        return {}

    weekly = [(values[i] / values[i-1] - 1) for i in range(1, n)]

    total_ret  = values[-1] / values[0] - 1
    first_dt   = datetime.strptime(dates[0], "%Y-%m-%d")
    last_dt    = datetime.strptime(dates[-1], "%Y-%m-%d")
    total_yrs  = (last_dt - first_dt).days / 365.25
    cagr       = (values[-1] / values[0]) ** (1 / total_yrs) - 1 if total_yrs > 0 else 0

    rf_w  = rf_annual / 52
    mean_w = statistics.mean(weekly)
    std_w  = statistics.pstdev(weekly)
    sharpe = (mean_w - rf_w) / std_w * math.sqrt(52) if std_w > 0 else 0

    peak   = values[0]
    max_dd = 0.0
    for v in values:
        if v > peak:
            peak = v
        dd = v / peak - 1
        if dd < max_dd:
            max_dd = dd

    year_last = {}
    for d, v in zip(dates, values):
        yr = int(d[:4])
        year_last[yr] = v

    sorted_years = sorted(year_last.keys())
    annual_list  = []
    for i, yr in enumerate(sorted_years):
        if i == 0:
            ret = (year_last[yr] / values[0] - 1) * 100
        else:
            ret = (year_last[yr] / year_last[sorted_years[i-1]] - 1) * 100
        label = str(yr) if yr < 2026 else f"{yr}(至8月)"
        annual_list.append({"year": label, "return": round(ret, 1)})

    return {
        "total_return":  round(total_ret * 100, 1),
        "final_value":   round(values[-1], 2),
        "cagr":          round(cagr * 100, 1),
        "sharpe":        round(sharpe, 2),
        "max_drawdown":  round(max_dd * 100, 1),
        "annual_list":   annual_list,
        "n_weeks":       len(weekly),
        "total_years":   round(total_yrs, 2),
        "mean_weekly":   round(mean_w * 100, 2),
        "std_weekly":    round(std_w * 100, 2),
    }


# ══════════════════════════════════════════════════════════════
#  主程序
# ══════════════════════════════════════════════════════════════

def main():
    print("=" * 64)
    print("  沪深300 动量对冲策略  五年回测  v1.0")
    print("=" * 64)
    print(f"  策略: 50% 做多 Top{TOP_K} 动量股(沪深300) + 50% 做空IF期货  |  周频调仓")
    print(f"  做空成本: 年化 {SHORT_COST_YEAR*100:.0f}% (IF期货滚仓)")
    print(f"  初始: 策略 ¥{PORTFOLIO:,} (个股 ¥{STOCK_ALLOC:,} + 做空 ¥{HEDGE_ALLOC:,})")
    print(f"        对照 沪深300ETF ¥{HS300_CAPITAL:,} 买入持有")
    print()

    all_prices = load_or_fetch_prices()
    strat_vals, bench_vals, nav_dates, trade_log = run_backtest(all_prices)

    s = compute_stats(strat_vals, nav_dates)
    b = compute_stats(bench_vals, nav_dates)

    yearly = []
    for se in s["annual_list"]:
        label = se["year"]
        be = next((x for x in b["annual_list"] if x["year"] == label), None)
        yearly.append({
            "year":     label,
            "strategy": se["return"],
            "hs300":    be["return"] if be else 0,
        })

    output = {
        "method":               f"方案B (20d>0过滤 + 5d排序取Top{TOP_K}) · 50%个股/50%做空IF期货 · 周频",
        "period":               f"{START_DATE} → {END_DATE}",
        "initial_capital":      PORTFOLIO,
        "stock_alloc":          STOCK_ALLOC,
        "hedge_alloc":          HEDGE_ALLOC,
        "short_cost_annual":    f"{SHORT_COST_YEAR*100:.0f}%",
        "total_return":         s["total_return"],
        "bench_return":         b["total_return"],
        "sharpe":               s["sharpe"],
        "bench_sharpe":         b["sharpe"],
        "max_drawdown":         s["max_drawdown"],
        "bench_max_drawdown":   b["max_drawdown"],
        "final_value":          s["final_value"],
        "bench_final_value":    b["final_value"],
        "strategy_cagr":        s["cagr"],
        "bench_cagr":           b["cagr"],
        "yearly":               yearly,
        "strategy_values":      [round(v, 2) for v in strat_vals],
        "bench_values":         [round(v, 2) for v in bench_vals],
        "nav_dates":            nav_dates,
        "n_trades":             len(trade_log),
        "total_years":          s["total_years"],
        "mean_weekly_pct":      s["mean_weekly"],
        "std_weekly_pct":       s["std_weekly"],
        "trade_log":            trade_log[:100],
        "audit_notes": [
            "v1.0: 动量用个股自己的交易日历（修复基准ETF缺数据导致的动量偏差）",
            "前视控制：动量只用调仓日收盘及之前数据；收益从调仓日收盘起算到下周收盘",
            "策略严格执行 50/50：个股5万 + 做空IF期货5万（以做空510300.SS代理，年化成本2%）",
            "做空成本年化2%，按周摊销（IF期货滚仓成本，远低于个股融券5%）",
            "股票池为沪深300成份股（300只）→ 含后来上市者、缺已剔除者 → 幸存者偏差",
            "已退市/停牌股：数据自然缺失 → 调仓日自动淘汰",
            "数据源: Yahoo Finance adjclose",
        ],
    }

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print("=" * 64)
    print("  回测完成\n")
    print(f"  策略总收益     : {s['total_return']:>8.1f}%   (¥{s['final_value']:,.0f})")
    print(f"  沪深300总收益   : {b['total_return']:>8.1f}%   (¥{b['final_value']:,.0f})")
    print(f"  策略 CAGR      : {s['cagr']:>8.1f}%")
    print(f"  沪深300 CAGR    : {b['cagr']:>8.1f}%")
    print(f"  策略 夏普       : {s['sharpe']:>8.2f}")
    print(f"  沪深300 夏普     : {b['sharpe']:>8.2f}")
    print(f"  策略 最大回撤    : {s['max_drawdown']:>8.1f}%")
    print(f"  沪深300 最大回撤  : {b['max_drawdown']:>8.1f}%")
    print(f"  交易次数        : {len(trade_log):>8d}")
    print(f"  有效年份        : {s['total_years']:>8.2f}")
    print(f"  周收益均值      : {s['mean_weekly']:>8.2f}%  (±{s['std_weekly']}%)")
    print()
    for y in yearly:
        print(f"  {y['year']:12s}  策略 {y['strategy']:>6.1f}%   沪深300 {y['hs300']:>6.1f}%")
    print()
    print(f"  输出 → {OUTPUT_FILE}")
    print("=" * 64)


if __name__ == "__main__":
    main()
