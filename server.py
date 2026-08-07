# -*- coding: utf-8 -*-
"""
沪深300动量选股 + IF期货对冲策略 — Flask后端
端口 5058 | 数据来源 Yahoo Finance
"""
import time, json, os, pickle
from datetime import datetime
import requests
from flask import Flask, jsonify, render_template_string

app = Flask(__name__)

PORT = 5058
TOP_K = 5
LOOKBACK = 20
SHORT_COST_YEAR = 0.02
DATA_FILE = os.path.join(os.path.dirname(__file__), "report_cache.json")
PRICE_CACHE = os.path.join(os.path.dirname(__file__), "price_cache.pkl")
BT_FILE = os.path.join(os.path.dirname(__file__), "backtest_5y.json")
TEMPLATE = os.path.join(os.path.dirname(__file__), "templates", "dashboard.html")

# ==== 沪深300成份股 ====
HS300_STOCKS = [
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
    "601006","601009","601012","601018","601021","601058","601059","601066",
    "601077","601088","601100","601111","601117","601127","601136","601138",
    "601166","601169","601186","601211","601225","601229","601238","601288",
    "601318","601319","601328","601336","601360","601377","601390","601398",
    "601456","601600","601601","601607","601618","601628","601633","601658",
    "601668","601669","601688","601689","601698","601727","601728","601766",
    "601788","601800","601816","601818","601825","601838","601857","601868",
    "601872","601877","601878","601881","601888","601898","601899","601901",
    "601916","601919","601939","601985","601988","601995","601998",
    "603019","603259","603260","603288","603296","603369","603392","603501",
    "603799","603893","603986","603993","605117","605499",
    "000001","000002","000063","000100","000157","000166","000301","000333",
    "000338","000408","000425","000538","000568","000596","000617","000625",
    "000630","000651","000657","000708","000725","000768","000776","000792",
    "000807","000858","000895","000938","000963","000975","000977","000988",
    "000999","001280","001391","001965","001979",
    "002001","002027","002028","002049","002050","002074","002142","002179",
    "002202","002230","002236","002241","002304","002311","002352","002353",
    "002371","002384","002415","002422","002460","002463","002466","002475",
    "002493","002532","002558","002594","002600","002602","002625","002648",
    "002709","002714","002736","002837","002916","002920","002938",
    "300014","300015","300033","300059","300122","300124","300251","300274",
    "300308","300316","300394","300408","300413","300418","300433","300442",
    "300450","300476","300498","300502","300628","300661","300750","300760",
    "300803","300832","300866","300896","300999",
    "301165","301236","301269","301308","302132",
    "688008","688009","688012","688036","688041","688047","688072","688082",
    "688111","688126","688169","688183","688223","688256","688271","688303",
    "688396","688472","688506","688521","688981",
]


def to_yahoo(tkr):
    """A股代码转 Yahoo Finance 后缀"""
    if tkr.startswith(("6","688")):
        return f"{tkr}.SS"
    return f"{tkr}.SZ"


def yahoo_prices(tickers):
    now = time.time()
    if os.path.exists(PRICE_CACHE):
        with open(PRICE_CACHE, "rb") as f:
            cache = pickle.load(f)
        # 兼容两种缓存格式：backtest裸数据 vs server包装数据
        if "_ts" in cache:
            if now - cache["_ts"] < 7200:
                return cache["data"]
            raw = cache["data"]
        else:
            raw = cache
        # 已有数据直接用，不重新拉取
        if raw and len(raw) > 50:
            return raw

    sess = requests.Session()
    sess.headers.update({"User-Agent": "Mozilla/5.0"})
    try:
        sess.get("https://fc.yahoo.com/", timeout=10)
        crumb = sess.get("https://query2.finance.yahoo.com/v1/test/getcrumb", timeout=10).text.strip()
    except:
        crumb = ""

    ts_end = int(now)
    ts_start = ts_end - 60 * 86400
    all_prices = {}
    for tkr in tickers + ["510300.SS"]:
        try:
            url = f"https://query2.finance.yahoo.com/v8/finance/chart/{tkr}?period1={ts_start}&period2={ts_end}&interval=1d&crumb={crumb}"
            r = sess.get(url, timeout=10)
            result = r.json()["chart"]["result"][0]
            adj = result["indicators"]["adjclose"][0]["adjclose"]
            ts_arr = result["timestamp"]
            all_prices[tkr] = {
                datetime.utcfromtimestamp(ts).strftime("%Y-%m-%d"): p
                for ts, p in zip(ts_arr, adj) if p is not None
            }
            time.sleep(0.2)
        except:
            pass

    cache = {"_ts": now, "data": all_prices}
    with open(PRICE_CACHE, "wb") as f:
        pickle.dump(cache, f)
    return all_prices


def compute_momentum(prices, ticker, recent_dates):
    vals = [prices[ticker].get(d) for d in recent_dates[-LOOKBACK:] if d in prices[ticker] and prices[ticker][d]]
    if len(vals) < 2:
        return None, None
    return round((vals[-1]/vals[0]-1)*100, 1), vals[-1]


def stock_momentum_5d(prices, ticker, today):
    if ticker not in prices:
        return None
    px = prices[ticker]
    stock_dates = sorted([d for d in px.keys() if d <= today and px[d] and px[d] > 0])
    if len(stock_dates) < 6:
        return None
    wk_start = stock_dates[-6]
    p_now = px.get(today)
    p_wk = px.get(wk_start)
    if not p_now or not p_wk or p_wk <= 0:
        return None
    return round((p_now / p_wk - 1) * 100, 1)


def build_report():
    tickers = [to_yahoo(t) for t in HS300_STOCKS]
    all_prices = yahoo_prices(tickers)

    bench_key = "510300.SS"
    hedge_key = "510300.SS"
    bench_dates = sorted(all_prices.get(bench_key, {}).keys())
    if not bench_dates:
        return {"error": "数据获取失败"}

    today = bench_dates[-1]

    bench_now = all_prices[bench_key].get(today)
    bench_lw = all_prices[bench_key].get(bench_dates[-5]) if len(bench_dates) >= 5 else None
    hedge_now = all_prices.get(hedge_key, {}).get(today)
    hedge_lw = all_prices.get(hedge_key, {}).get(bench_dates[-5]) if len(bench_dates) >= 5 else None
    bench_w = round((bench_now/bench_lw-1)*100, 1) if bench_now and bench_lw else 0
    hedge_w = round((hedge_now/hedge_lw-1)*100, 1) if hedge_now and hedge_lw else 0
    short_w = round(-hedge_w, 1) if hedge_w else 0

    momentum_list = []
    for tkr in tickers:
        if tkr not in all_prices:
            continue
        mom, price = compute_momentum(all_prices, tkr, bench_dates)
        if mom is not None and price is not None:
            mom5 = stock_momentum_5d(all_prices, tkr, today)
            code = tkr.replace(".SS","").replace(".SZ","")
            momentum_list.append({
                "symbol": code,
                "momentum": mom, "momentum_5d": mom5, "price": round(price, 2)
            })

    momentum_list.sort(key=lambda x: x["momentum"] or -999, reverse=True)
    for i, m in enumerate(momentum_list):
        m["rank"] = i + 1

    qualified = [m for m in momentum_list if m["momentum"] > 0 and m["momentum_5d"] is not None]
    qualified.sort(key=lambda x: x["momentum_5d"], reverse=True)
    top_k = qualified[:TOP_K]
    top_k_syms = {m["symbol"] for m in top_k}

    try:
        old_data = json.load(open(DATA_FILE)) if os.path.exists(DATA_FILE) else {}
    except:
        old_data = {}
    old_holdings = set(old_data.get("top_symbols", []))
    added = top_k_syms - old_holdings
    removed = old_holdings - top_k_syms
    kept = top_k_syms & old_holdings

    stock_ret = 0; cnt = 0
    for m in top_k:
        mom5 = stock_momentum_5d(all_prices, to_yahoo(m["symbol"]), today)
        if mom5 is not None:
            stock_ret += mom5; cnt += 1
        m["momentum_5d"] = mom5
    stock_avg = stock_ret / cnt if cnt > 0 else 0
    weekly_cost = SHORT_COST_YEAR / 52 * 100
    strat_w = round(stock_avg * 0.5 + (short_w - weekly_cost) * 0.5, 1)

    week_candidates = [m for m in momentum_list if m["momentum_5d"] is not None]
    week_candidates.sort(key=lambda x: x["momentum_5d"], reverse=True)
    week_top5 = [{"symbol": m["symbol"], "momentum_5d": m["momentum_5d"], "price": m["price"]}
                 for m in week_candidates[:5]]

    rank_order = {m["symbol"]: i for i, m in enumerate(top_k)}
    sorted_added = sorted(added, key=lambda s: rank_order.get(s, 99))
    sorted_kept = sorted(kept, key=lambda s: rank_order.get(s, 99))
    sorted_top_symbols = sorted(top_k_syms, key=lambda s: rank_order.get(s, 99))

    report = {
        "date": today,
        "pool_size": len(momentum_list),
        "momentum_top5": top_k,
        "week_top5": week_top5,
        "top_symbols": sorted_top_symbols,
        "changes": {
            "added": [{"symbol": s, "momentum": next((m["momentum"] for m in top_k if m["symbol"]==s),0)} for s in sorted_added],
            "removed": sorted(removed),
            "kept": sorted_kept,
        },
        "performance": {
            "strategy_w": strat_w,
            "bench_w": bench_w,
            "hedge_w": hedge_w,
            "short_w": short_w,
        },
        "full_momentum": momentum_list[:30],
        "backtest": None,
        "all_holdings": [{"symbol": m["symbol"], "momentum": m["momentum"], "momentum_5d": m.get("momentum_5d"), "price": m["price"]} for m in top_k],
    }

    with open(DATA_FILE, "w") as f:
        json.dump(report, f, ensure_ascii=False, default=str)

    return report


@app.route("/")
def index():
    with open(TEMPLATE, encoding="utf-8") as f:
        tpl = f.read()
    report = build_report()
    if os.path.exists(BT_FILE):
        with open(BT_FILE, encoding="utf-8") as f:
            report["backtest"] = json.load(f)
    snap = json.dumps(report, ensure_ascii=False)
    html = tpl.replace("__SNAP__", snap)
    return html


@app.route("/api/report")
def api_report():
    r = build_report()
    if os.path.exists(BT_FILE):
        with open(BT_FILE, encoding="utf-8") as f:
            r["backtest"] = json.load(f)
    return jsonify(r)


@app.route("/api/refresh")
def api_refresh():
    if os.path.exists(PRICE_CACHE):
        os.remove(PRICE_CACHE)
    report = build_report()
    return jsonify({"ok": True, "date": report["date"]})


if __name__ == "__main__":
    print(f"沪深300动量对冲策略 端口 {PORT}")
    app.run(host="0.0.0.0", port=PORT, threaded=True, debug=False)
