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
BT_FILE = os.path.join(os.path.dirname(__file__), "backtest_5y_pit.json")  # PIT版回测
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

NAME_MAP = {
    "600000":"浦发银行","600009":"上海机场","600010":"包钢股份","600011":"华能国际","600015":"华夏银行",
    "600016":"民生银行","600018":"上港集团","600019":"宝钢股份","600023":"浙能电力","600025":"华能水电",
    "600026":"中远海能","600027":"华电国际","600028":"中国石化","600029":"南方航空","600030":"中信证券",
    "600031":"三一重工","600036":"招商银行","600039":"四川路桥","600048":"保利发展","600050":"中国联通",
    "600061":"国投资本","600066":"宇通客车","600085":"同仁堂","600089":"特变电工","600104":"上汽集团",
    "600111":"北方稀土","600115":"中国东航","600118":"中国卫星","600150":"中国船舶","600160":"巨化股份",
    "600176":"中国巨石","600183":"生益科技","600188":"兖矿能源","600196":"复星医药","600219":"南山铝业",
    "600221":"海航控股","600233":"圆通速递","600276":"恒瑞医药","600309":"万华化学","600346":"恒力石化",
    "600362":"江西铜业","600372":"中航机载","600406":"国电南瑞","600415":"小商品城","600426":"华鲁恒升",
    "600436":"片仔癀","600438":"通威股份","600460":"士兰微","600482":"中国动力","600489":"中金黄金",
    "600515":"海航控股","600519":"贵州茅台","600522":"中天科技","600547":"山东黄金","600549":"厦门钨业",
    "600570":"恒生电子","600584":"长电科技","600585":"海螺水泥","600588":"用友网络","600600":"青岛啤酒",
    "600660":"福耀玻璃","600674":"川投能源","600690":"海尔智家","600741":"华域汽车","600760":"中航沈飞",
    "600795":"国电电力","600803":"新奥股份","600809":"山西汾酒","600845":"宝信软件","600875":"东方电气",
    "600886":"国投电力","600887":"伊利股份","600893":"航发动力","600900":"长江电力","600905":"三峡能源",
    "600918":"中泰证券","600919":"江苏银行","600926":"杭州银行","600930":"中信证券","600938":"中国海油",
    "600941":"中国移动","600958":"东方证券","600989":"宝丰能源","600999":"招商证券",
    "601006":"大秦铁路","601009":"南京银行","601012":"隆基绿能","601018":"宁波港","601021":"春秋航空",
    "601058":"赛轮轮胎","601059":"信达证券","601066":"中信建投","601077":"渝农商行","601088":"中国神华",
    "601100":"恒立液压","601111":"中国国航","601117":"中国化学","601127":"赛力斯","601136":"首创证券",
    "601138":"工业富联","601166":"兴业银行","601169":"北京银行","601186":"中国铁建","601211":"国泰海通",
    "601225":"陕西煤业","601229":"上海银行","601238":"广汽集团","601288":"农业银行","601318":"中国平安",
    "601319":"中国人保","601328":"交通银行","601336":"新华保险","601360":"三六零","601377":"兴业证券",
    "601390":"中国中铁","601398":"工商银行","601456":"国联证券","601600":"中国铝业","601601":"中国太保",
    "601607":"上海医药","601618":"中国中冶","601628":"中国人寿","601633":"长城汽车","601658":"邮储银行",
    "601668":"中国建筑","601669":"中国电建","601688":"华泰证券","601689":"拓普集团","601698":"中国卫通",
    "601727":"上海电气","601728":"中国电信","601766":"中国中车","601788":"光大证券","601800":"中国交建",
    "601816":"京沪高铁","601818":"光大银行","601825":"沪农商行","601838":"成都银行","601857":"中国石油",
    "601868":"中国能建","601872":"招商轮船","601877":"正泰电器","601878":"浙商证券","601881":"中国银河",
    "601888":"中国中免","601898":"中煤能源","601899":"紫金矿业","601901":"方正证券","601916":"浙商银行",
    "601919":"中远海控","601939":"建设银行","601985":"中国核电","601988":"中国银行","601995":"中金公司",
    "601998":"中信银行",
    "603019":"中科曙光","603259":"药明康德","603260":"合盛硅业","603288":"海天味业","603296":"华勤技术",
    "603369":"今世缘","603392":"万泰生物","603501":"韦尔股份","603799":"华友钴业","603893":"瑞芯微",
    "603986":"兆易创新","603993":"洛阳钼业","605117":"德业股份","605499":"东鹏饮料",
    "000001":"平安银行","000002":"万科A","000063":"中兴通讯","000100":"TCL科技","000157":"中联重科",
    "000166":"申万宏源","000301":"东方盛虹","000333":"美的集团","000338":"潍柴动力","000408":"藏格矿业",
    "000425":"徐工机械","000538":"云南白药","000568":"泸州老窖","000596":"古井贡酒","000617":"中油资本",
    "000625":"长安汽车","000630":"铜陵有色","000651":"格力电器","000657":"中钨高新","000708":"中信特钢",
    "000725":"京东方A","000768":"中航西飞","000776":"广发证券","000792":"盐湖股份","000807":"云铝股份",
    "000858":"五粮液","000895":"双汇发展","000938":"紫光股份","000963":"华东医药","000975":"山金国际",
    "000977":"浪潮信息","000988":"华工科技","000999":"华润三九","001280":"中国铀业","001391":"国货航",
    "001965":"招商公路","001979":"招商蛇口",
    "002001":"新和成","002027":"分众传媒","002028":"思源电气","002049":"紫光国微","002050":"三花智控",
    "002074":"国轩高科","002142":"宁波银行","002179":"中航光电","002202":"金风科技","002230":"科大讯飞",
    "002236":"大华股份","002241":"歌尔股份","002304":"洋河股份","002311":"海大集团","002352":"顺丰控股",
    "002353":"杰瑞股份","002371":"北方华创","002384":"东山精密","002415":"海康威视","002422":"科伦药业",
    "002460":"赣锋锂业","002463":"沪电股份","002466":"天齐锂业","002475":"立讯精密","002493":"荣盛石化",
    "002532":"天山铝业","002558":"巨人网络","002594":"比亚迪","002600":"领益智造","002602":"世纪华通",
    "002625":"光启技术","002648":"卫星化学","002709":"天赐材料","002714":"牧原股份","002736":"国信证券",
    "002837":"英维克","002916":"深南电路","002920":"德赛西威","002938":"鹏鼎控股",
    "300014":"亿纬锂能","300015":"爱尔眼科","300033":"同花顺","300059":"东方财富","300122":"智飞生物",
    "300124":"汇川技术","300251":"光线传媒","300274":"阳光电源","300308":"中际旭创","300316":"晶盛机电",
    "300394":"天孚通信","300408":"三环集团","300413":"芒果超媒","300418":"昆仑万维","300433":"蓝思科技",
    "300442":"润泽科技","300450":"先导智能","300476":"胜宏科技","300498":"温氏股份","300502":"新易盛",
    "300628":"亿联网络","300661":"圣邦股份","300750":"宁德时代","300760":"迈瑞医疗","300803":"指南针",
    "300832":"新产业","300866":"安克创新","300896":"爱美客","300999":"金龙鱼",
    "301165":"锐捷网络","301236":"软通动力","301269":"华大九天","301308":"江波龙","302132":"中航成飞",
    "688008":"澜起科技","688009":"中国通号","688012":"中微公司","688036":"传音控股","688041":"海光信息",
    "688047":"龙芯中科","688072":"拓荆科技","688082":"盛美上海","688111":"金山办公","688126":"沪硅产业",
    "688169":"石头科技","688183":"生益电子","688223":"晶科能源","688256":"寒武纪","688271":"联影医疗",
    "688303":"大全能源","688396":"华润微","688472":"阿特斯","688506":"百利天恒","688521":"芯原股份",
    "688981":"中芯国际",
}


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
                "name": NAME_MAP.get(code, ""),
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
            "added": [{"symbol": s, "name": NAME_MAP.get(s,""), "momentum": next((m["momentum"] for m in top_k if m["symbol"]==s),0)} for s in sorted_added],
            "removed": [{"symbol": s, "name": NAME_MAP.get(s,"")} for s in sorted(removed)],
            "kept": [{"symbol": s, "name": NAME_MAP.get(s,"")} for s in sorted_kept],
        },
        "performance": {
            "strategy_w": strat_w,
            "bench_w": bench_w,
            "hedge_w": hedge_w,
            "short_w": short_w,
        },
        "full_momentum": momentum_list[:30],
        "backtest": None,
        "all_holdings": [{"symbol": m["symbol"], "name": m.get("name",""), "momentum": m["momentum"], "momentum_5d": m.get("momentum_5d"), "price": m["price"]} for m in top_k],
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
