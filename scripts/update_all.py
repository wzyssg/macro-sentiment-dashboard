#!/usr/bin/env python3
"""
Daily updater for Macro Sentiment Dashboard (Blocks 1-6).
Fetches 100% free public APIs with automatic fallback to existing cached data
embedded inside blocks/*.html, then rebuilds the single-file index.html hub.
"""
import base64
import csv
import datetime as dt
import gzip
import io
import json
import os
import re
import time
import urllib.parse
import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BLOCKS_DIR = os.path.join(ROOT, "blocks")
DATA_DIR = os.path.join(ROOT, "data")
INDEX_HTML = os.path.join(ROOT, "index.html")

UA = "Mozilla/5.0 (compatible; MacroSentimentBot/1.0; +https://github.com)"
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": UA})


def load_embedded_json(html_path, var_name):
    with open(html_path, "r", encoding="utf-8") as f:
        s = f.read()
    m = re.search(rf'const\s+{var_name}\s*=\s*(\{{.*?\}});\s*\n', s, re.S)
    if not m:
        m = re.search(rf'const\s+{var_name}\s*=\s*(\{{.*?\}});', s, re.S)
    if not m:
        raise RuntimeError(f"Could not find `const {var_name}` in {html_path}")
    return s, json.loads(m.group(1)), m.span(1)


def save_embedded_json(html_path, html_str, span, data_obj):
    data_json = json.dumps(data_obj, ensure_ascii=False, separators=(",", ":"))
    new_html = html_str[:span[0]] + data_json + html_str[span[1]:]
    with open(html_path, "w", encoding="utf-8") as f:
        f.write(new_html)


def fetch_fred_csv(series_id):
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
    r = SESSION.get(url, timeout=30)
    r.raise_for_status()
    out = {}
    reader = csv.reader(io.StringIO(r.text))
    next(reader, None)
    for row in reader:
        if len(row) < 2 or not row[0] or row[1] in ("", "."):
            continue
        try:
            out[row[0]] = float(row[1])
        except ValueError:
            pass
    return out


def fetch_yahoo_daily(symbol, start_date="2020-01-01"):
    p1 = int(dt.datetime.strptime(start_date, "%Y-%m-%d").replace(tzinfo=dt.timezone.utc).timestamp())
    p2 = int(time.time()) + 86400
    enc = urllib.parse.quote(symbol, safe="")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{enc}?period1={p1}&period2={p2}&interval=1d"
    r = SESSION.get(url, timeout=30)
    r.raise_for_status()
    js = r.json()
    res = js["chart"]["result"][0]
    ts = res.get("timestamp", [])
    closes = res["indicators"]["quote"][0].get("close", [])
    out = {}
    for t, c in zip(ts, closes):
        if c is None:
            continue
        d = dt.datetime.fromtimestamp(t, tz=dt.timezone.utc).strftime("%Y-%m-%d")
        out[d] = float(c)
    return out


def merge_series(existing_list, new_map, round_n=4):
    merged = {item["d"]: item["v"] for item in existing_list}
    for d, v in new_map.items():
        if v is not None:
            merged[d] = round(v, round_n)
    return [{"d": d, "v": merged[d]} for d in sorted(merged.keys())]


def update_block1():
    """Liquidity & Financial Conditions (FRED + OFR FSI)."""
    path = os.path.join(BLOCKS_DIR, "liquidity_dashboard.html")
    html_str, data, span = load_embedded_json(path, "RAW_DATA")
    status = {}

    fred_direct = {
        "dfii10": ("DFII10", 2),
        "t10y2y": ("T10Y2Y", 2),
        "nfci": ("NFCI", 3),
        "anfci": ("ANFCI", 3),
        "nfci_risk": ("NFCIRISK", 3),
        "nfci_credit": ("NFCILEVERAGE", 3),
        "nfci_leverage": ("NFCICREDIT", 3),
    }
    for key, (sid, rn) in fred_direct.items():
        try:
            # Keep credit/leverage mapped accurately
            if key == "nfci_credit":
                sid = "NFCICREDIT"
            elif key == "nfci_leverage":
                sid = "NFCILEVERAGE"
            m = fetch_fred_csv(sid)
            if m:
                data[key] = merge_series(data.get(key, []), m, rn)
                status[key] = data[key][-1]["d"]
        except Exception as e:
            status[key] = f"cached ({e})"

    # WALCL & Reserves (millions -> trillions)
    for key, sid in [("walcl", "WALCL"), ("reserves", "WRESBAL")]:
        try:
            m = {d: v / 1_000_000.0 for d, v in fetch_fred_csv(sid).items()}
            if m:
                data[key] = merge_series(data.get(key, []), m, 4)
                status[key] = data[key][-1]["d"]
        except Exception as e:
            status[key] = f"cached ({e})"

    # TGA (WTREGEN weekly or Treasury DTS daily)
    try:
        r = SESSION.get(
            "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/dts/operating_cash_balance"
            "?filter=record_date:gte:2024-01-01,account_type:eq:Treasury%20General%20Account%20(TGA)%20Closing%20Balance"
            "&page[size]=1000&sort=-record_date",
            timeout=30,
        )
        r.raise_for_status()
        rows = r.json().get("data", [])
        m = {}
        for row in rows:
            d = row.get("record_date")
            val = row.get("open_today_bal") or row.get("close_today_bal")
            if d and val and val != "null":
                m[d] = float(val) / 1000.0  # millions -> billions
        if m:
            data["tga"] = merge_series(data.get("tga", []), m, 3)
            status["tga"] = data["tga"][-1]["d"]
    except Exception as e:
        status["tga"] = f"cached ({e})"

    # SOFR - IORB (bps)
    try:
        sofr = fetch_fred_csv("SOFR")
        iorb = fetch_fred_csv("IORB")
        common = sorted(set(sofr) & set(iorb))
        m = {d: (sofr[d] - iorb[d]) * 100.0 for d in common}
        if m:
            data["sofr_iorb"] = merge_series(data.get("sofr_iorb", []), m, 2)
            status["sofr_iorb"] = data["sofr_iorb"][-1]["d"]
    except Exception as e:
        status["sofr_iorb"] = f"cached ({e})"

    # 6M Treasury - Fed target midpoint (bps)
    try:
        dgs6 = fetch_fred_csv("DGS6MO")
        lo = fetch_fred_csv("DFEDTARL")
        hi = fetch_fred_csv("DFEDTARU")
        common = sorted(set(dgs6) & set(lo) & set(hi))
        m = {d: (dgs6[d] - 0.5 * (lo[d] + hi[d])) * 100.0 for d in common}
        if m:
            data["dgs6m_spread"] = merge_series(data.get("dgs6m_spread", []), m, 1)
            status["dgs6m_spread"] = data["dgs6m_spread"][-1]["d"]
    except Exception as e:
        status["dgs6m_spread"] = f"cached ({e})"

    # OFR Financial Stress Index
    try:
        r = SESSION.get("https://www.financialresearch.gov/financial-stress-index/data/fsi.csv", timeout=30)
        r.raise_for_status()
        existing = {row["d"]: row for row in data.get("ofr_fsi", [])}
        reader = csv.DictReader(io.StringIO(r.text))
        for row in reader:
            d = row.get("Date")
            if not d:
                continue
            try:
                existing[d] = {
                    "d": d,
                    "v": round(float(row["OFR FSI"]), 3),
                    "cr": round(float(row["Credit"]), 3),
                    "eq": round(float(row["Equity valuation"]), 3),
                    "sa": round(float(row["Safe assets"]), 3),
                    "fu": round(float(row["Funding"]), 3),
                    "vo": round(float(row["Volatility"]), 3),
                    "us": round(float(row["United States"]), 3),
                    "ae": round(float(row["Other advanced economies"]), 3),
                    "em": round(float(row["Emerging markets"]), 3),
                }
            except Exception:
                continue
        data["ofr_fsi"] = [existing[d] for d in sorted(existing.keys())]
        status["ofr_fsi"] = data["ofr_fsi"][-1]["d"]
    except Exception as e:
        status["ofr_fsi"] = f"cached ({e})"

    save_embedded_json(path, html_str, span, data)
    return status


def update_block2():
    """Asset vs Volatility (Yahoo Finance)."""
    path = os.path.join(BLOCKS_DIR, "asset_vs_vol_preview.html")
    html_str, data, span = load_embedded_json(path, "DATA")
    status = {}
    pairs = {
        "spx": ("^GSPC", "^VIX"),
        "gold": ("GLD", "^GVZ"),
        "oil": ("USO", "^OVX"),
    }
    for key, (asym, vsym) in pairs.items():
        try:
            last_d = data[key][-1]["d"] if data.get(key) else "2020-01-01"
            start = (dt.datetime.strptime(last_d, "%Y-%m-%d") - dt.timedelta(days=30)).strftime("%Y-%m-%d")
            a = fetch_yahoo_daily(asym, start)
            v = fetch_yahoo_daily(vsym, start)
            merged = {r["d"]: r for r in data.get(key, [])}
            for d in sorted(set(a) & set(v)):
                merged[d] = {"d": d, "vol": round(v[d], 2), "asset": round(a[d], 2)}
            data[key] = [merged[d] for d in sorted(merged.keys())]
            status[key] = data[key][-1]["d"]
        except Exception as e:
            status[key] = f"cached ({e})"
    save_embedded_json(path, html_str, span, data)
    return status


def update_block3():
    """Credit Spreads (FRED OAS + cached Fed EBP)."""
    path = os.path.join(BLOCKS_DIR, "credit_spreads_preview.html")
    html_str, data, span = load_embedded_json(path, "DATA")
    status = {}
    fred_map = {
        "hy": "BAMLH0A0HYM2",
        "ig": "BAMLC0A0CM",
        "ccc": "BAMLH0A3HYC",
        "em": "BAMLEMCBPIOAS",
        "eu_hy": "BAMLHE00EHYIOAS",
    }
    for key, sid in fred_map.items():
        try:
            m = fetch_fred_csv(sid)
            if m:
                # Keep trailing 3 years matching original Block 3 window
                merged = merge_series(data.get(key, []), m, 2)
                cutoff = (dt.date.today() - dt.timedelta(days=365 * 3 + 10)).strftime("%Y-%m-%d")
                data[key] = [r for r in merged if r["d"] >= cutoff]
                status[key] = data[key][-1]["d"]
        except Exception as e:
            status[key] = f"cached ({e})"
    # Fed EBP CSV (optional monthly update)
    try:
        r = SESSION.get("https://www.federalreserve.gov/econres/notes/feds-notes/ebp_csv.csv", timeout=30)
        r.raise_for_status()
        reader = csv.DictReader(io.StringIO(r.text))
        m = {}
        for row in reader:
            d = row.get("date")
            val = row.get("ebp")
            if d and val not in (None, "", "."):
                m[d] = float(val)
        if m:
            data["ebp"] = merge_series(data.get("ebp", []), m, 3)
            status["ebp"] = data["ebp"][-1]["d"]
    except Exception as e:
        status["ebp"] = f"cached ({e})"
    save_embedded_json(path, html_str, span, data)
    return status


def update_block4():
    """Risk-On vs Risk-Off Ratios (Yahoo Finance)."""
    path = os.path.join(BLOCKS_DIR, "risk_on_off_preview.html")
    html_str, data, span = load_embedded_json(path, "DATA")
    status = {}
    ratios = {
        "xly_xlp": ("XLY", "XLP", 1.0),
        "sphb_splv": ("SPHB", "SPLV", 1.0),
        "cu_au": ("HG=F", "GC=F", 1000.0),
    }
    for key, (num, den, mult) in ratios.items():
        try:
            last_d = data[key][-1]["d"] if data.get(key) else "2020-01-01"
            start = (dt.datetime.strptime(last_d, "%Y-%m-%d") - dt.timedelta(days=30)).strftime("%Y-%m-%d")
            a = fetch_yahoo_daily(num, start)
            b = fetch_yahoo_daily(den, start)
            m = {d: (a[d] / b[d]) * mult for d in sorted(set(a) & set(b)) if b[d] > 0}
            if m:
                data[key] = merge_series(data.get(key, []), m, 4)
                status[key] = data[key][-1]["d"]
        except Exception as e:
            status[key] = f"cached ({e})"
    try:
        last_d = data["dxy"][-1]["d"] if data.get("dxy") else "2020-01-01"
        start = (dt.datetime.strptime(last_d, "%Y-%m-%d") - dt.timedelta(days=30)).strftime("%Y-%m-%d")
        dxy = fetch_yahoo_daily("DX-Y.NYB", start)
        if dxy:
            data["dxy"] = merge_series(data.get("dxy", []), dxy, 2)
            status["dxy"] = data["dxy"][-1]["d"]
    except Exception as e:
        status["dxy"] = f"cached ({e})"
    save_embedded_json(path, html_str, span, data)
    return status


def update_block6():
    """CFTC Disaggregated Positioning & Soy/Crude Prices."""
    path = os.path.join(BLOCKS_DIR, "positioning_leverage_preview.html")
    html_str, data, span = load_embedded_json(path, "DATA")
    status = {}
    cftc_codes = {
        "soybean": ("005602", "ZS=F"),
        "soyoil": ("007601", "ZL=F"),
        "soymeal": ("026603", "ZM=F"),
        "crude": ("067651", "CL=F"),
    }
    base_url = "https://publicreporting.cftc.gov/resource/72hh-3qpy.json"
    for name, (code, ysym) in cftc_codes.items():
        try:
            r = SESSION.get(
                f"{base_url}?cftc_contract_market_code={code}&$order=report_date_as_yyyy_mm_dd%20DESC&$limit=30",
                timeout=30,
            )
            r.raise_for_status()
            rows = r.json()
            px = fetch_yahoo_daily(ysym, (dt.date.today() - dt.timedelta(days=180)).strftime("%Y-%m-%d"))
            px_dates = sorted(px.keys())

            def nearest_px(target_d):
                cands = [d for d in px_dates if d <= target_d]
                return round(px[cands[-1]], 2) if cands else None

            existing = {x["d"]: x for x in data["cftc_core"].get(name, [])}
            all_vals = list(existing.values())
            for row in rows:
                d = (row.get("report_date_as_yyyy_mm_dd") or "")[:10]
                if not d or d in existing:
                    continue
                oi = float(row.get("open_interest_all") or 0)
                if oi <= 0:
                    continue
                ml_l = float(row.get("m_money_positions_long_all") or 0)
                ml_s = float(row.get("m_money_positions_short_all") or 0)
                vn = round((ml_l - ml_s) / oi * 100.0, 2)
                vg = round((ml_l + ml_s) / oi * 100.0, 2)
                lng = round(ml_l / oi * 100.0, 2)
                sht = round(ml_s / oi * 100.0, 2)
                p = nearest_px(d)
                existing[d] = {"d": d, "vn": vn, "vg": vg, "pn": 50.0, "pg": 50.0, "lng": lng, "sht": sht, "px": p}

            series = [existing[d] for d in sorted(existing.keys())]
            # Recompute 156-week (~3y) rolling percentile for pn/pg
            vns = [x["vn"] for x in series]
            vgs = [x["vg"] for x in series]
            for i in range(len(series)):
                w_start = max(0, i - 155)
                wv_n = vns[w_start:i + 1]
                wv_g = vgs[w_start:i + 1]
                series[i]["pn"] = round(sum(1 for z in wv_n if z <= vns[i]) / len(wv_n) * 100.0, 1)
                series[i]["pg"] = round(sum(1 for z in wv_g if z <= vgs[i]) / len(wv_g) * 100.0, 1)

            data["cftc_core"][name] = series
            status[name] = series[-1]["d"]
        except Exception as e:
            status[name] = f"cached ({e})"
    save_embedded_json(path, html_str, span, data)
    return status


def rebuild_index_html():
    blocks = [
        ("b1", "板块一", "流动性", "liquidity_dashboard.html"),
        ("b2", "板块二", "波动率", "asset_vs_vol_preview.html"),
        ("b3", "板块三", "信用利差", "credit_spreads_preview.html"),
        ("b4", "板块四", "资金轮动", "risk_on_off_preview.html"),
        ("b5", "板块五", "市场宽度", "breadth_correlation_preview.html"),
        ("b6", "板块六", "仓位雷达", "positioning_leverage_preview.html"),
    ]
    payload = {}
    meta = []
    for bid, short_name, full_name, fn in blocks:
        raw = open(os.path.join(BLOCKS_DIR, fn), "rb").read()
        gz = gzip.compress(raw, compresslevel=9)
        payload[bid] = base64.b64encode(gz).decode("ascii")
        meta.append({"id": bid, "short": short_name, "name": full_name, "file": fn})

    # Patch BLOCK_DATA inside existing index.html preserving exact layout
    with open(INDEX_HTML, "r", encoding="utf-8") as f:
        s = f.read()
    payload_json = json.dumps(payload, separators=(",", ":"))
    s_new, n = re.subn(r'const BLOCK_DATA = \{.*?\};', f'const BLOCK_DATA = {payload_json};', s, count=1, flags=re.S)
    if n != 1:
        raise RuntimeError("Could not patch BLOCK_DATA in index.html")
    with open(INDEX_HTML, "w", encoding="utf-8") as f:
        f.write(s_new)


def main():
    report = {
        "updated_at_utc": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "blocks": {},
    }
    for name, fn in [
        ("b1_liquidity", update_block1),
        ("b2_volatility", update_block2),
        ("b3_credit", update_block3),
        ("b4_risk_on_off", update_block4),
        ("b6_positioning", update_block6),
    ]:
        try:
            report["blocks"][name] = fn()
        except Exception as e:
            report["blocks"][name] = {"error": str(e)}

    report["blocks"]["b5_breadth_corr"] = "cached (48-variety breadth & cross-market correlations preserved; extend Sina/Yahoo script if needed)"

    rebuild_index_html()
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(os.path.join(DATA_DIR, "last_update.json"), "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
