import os
import io
import warnings
import requests
import pandas as pd
import numpy as np
from datetime import datetime

warnings.filterwarnings("ignore")

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
}

def safe_float(val, default=0.0):
    if val is None:
        return default
    s = str(val).replace(",", "").replace("%", "").replace("+", "").strip()
    if s in ("", "-", "--", "N/A", "nan", "None", "X"):
        return default
    try:
        return float(s)
    except Exception:
        return default

def fetch_json(url, timeout=30):
    try:
        r = requests.get(url, headers=HEADERS, timeout=timeout)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        print(f"[警告] 抓取失敗 {url}: {e}")
        return []

def classify_security(code: str, base_market: str):
    """
    篩選目標標的：
    1. ETF：以 00 開頭，長度 4~6 碼（如 0050、00878、00940、00679B）
    2. 一般上市櫃普通股：4 碼純數字且非 00 開頭
    """
    code = str(code).strip()
    if code.startswith("00") and 4 <= len(code) <= 6 and code[:4].isdigit():
        return "ETF"
    if len(code) == 4 and code.isdigit() and not code.startswith("00"):
        return base_market
    return None

def fetch_all_prices():
    """一次抓取全市場上市 (TWSE) + 上櫃 (TPEx) + ETF 收盤行情"""
    records = []

    # 1. 上市 TWSE（含上市 ETF）
    twse_data = fetch_json("https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL")
    for item in twse_data:
        code = str(item.get("Code", "")).strip()
        mkt = classify_security(code, "上市")
        if not mkt:
            continue
        close_p = safe_float(item.get("ClosingPrice"))
        change_v = safe_float(item.get("Change"))
        if close_p <= 0:
            continue
        prev_p = close_p - change_v
        change_pct = (change_v / prev_p * 100.0) if prev_p > 0 else 0.0
        vol = safe_float(item.get("TradeVolume"))
        high_p = safe_float(item.get("HighestPrice"), close_p)
        low_p = safe_float(item.get("LowestPrice"), close_p)
        open_p = safe_float(item.get("OpeningPrice"), close_p)
        records.append({
            "stock_id": code,
            "stock_name": str(item.get("Name", "")).strip(),
            "market": mkt,
            "price": round(close_p, 2),
            "open": round(open_p, 2),
            "high": round(high_p, 2),
            "low": round(low_p, 2),
            "change_pct": round(change_pct, 2),
            "volume": int(vol / 1000),
        })

    # 2. 上櫃 TPEx（含上櫃債券/股票 ETF）
    tpex_data = fetch_json("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_daily_close_quotes")
    for item in tpex_data:
        code = str(item.get("SecuritiesCompanyCode", "")).strip()
        mkt = classify_security(code, "上櫃")
        if not mkt:
            continue
        close_p = safe_float(item.get("Close"))
        change_v = safe_float(item.get("Change"))
        if close_p <= 0:
            continue
        prev_p = close_p - change_v
        change_pct = (change_v / prev_p * 100.0) if prev_p > 0 else 0.0
        vol = safe_float(item.get("TradingShares"))
        high_p = safe_float(item.get("High"), close_p)
        low_p = safe_float(item.get("Low"), close_p)
        open_p = safe_float(item.get("Open"), close_p)
        records.append({
            "stock_id": code,
            "stock_name": str(item.get("CompanyName", "")).strip(),
            "market": mkt,
            "price": round(close_p, 2),
            "open": round(open_p, 2),
            "high": round(high_p, 2),
            "low": round(low_p, 2),
            "change_pct": round(change_pct, 2),
            "volume": int(vol / 1000),
        })

    df = pd.DataFrame(records)
    if not df.empty:
        df = df.drop_duplicates(subset=["stock_id"], keep="first")
    etf_cnt = int((df["market"] == "ETF").sum()) if not df.empty else 0
    print(f"已取得全市場行情：{len(df)} 檔（含 ETF {etf_cnt} 檔）")
    return df

def fetch_all_valuation():
    """一次抓取全市場殖利率、本益比、股價淨值比"""
    rows = []
    for item in fetch_json("https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL"):
        code = str(item.get("Code", "")).strip()
        if classify_security(code, "上市"):
            rows.append({
                "stock_id": code,
                "yield_pct": safe_float(item.get("DividendYield")),
                "pe_ratio": safe_float(item.get("PEratio")),
                "pb_ratio": safe_float(item.get("PBratio")),
            })
    for item in fetch_json("https://www.tpex.org.tw/openapi/v1/tpex_mainboard_peratio_analysis"):
        code = str(item.get("SecuritiesCompanyCode", "")).strip()
        if classify_security(code, "上櫃"):
            rows.append({
                "stock_id": code,
                "yield_pct": safe_float(item.get("YieldRatio")),
                "pe_ratio": safe_float(item.get("PriceEarningRatio")),
                "pb_ratio": safe_float(item.get("PriceBookRatio")),
            })
    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.drop_duplicates(subset=["stock_id"], keep="first")
    print(f"已取得全市場估值資料：{len(df)} 檔")
    return df

def fetch_all_revenue():
    """一次抓取全市場最新月營收年增率 (YoY) 與累計年增率"""
    rows = []
    urls = [
        "https://openapi.twse.com.tw/v1/opendata/t187ap05_L",
        "https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O",
    ]
    for url in urls:
        for item in fetch_json(url):
            code = str(item.get("公司代號", "")).strip()
            if classify_security(code, "上市"):
                rows.append({
                    "stock_id": code,
                    "rev_yoy": safe_float(item.get("營業收入-去年同月增減(%)")),
                    "cum_rev_yoy": safe_float(item.get("累計營業收入-前期比較增減(%)")),
                })
    df = pd.DataFrame(rows)
    if not df.empty:
        df = df.drop_duplicates(subset=["stock_id"], keep="first")
    print(f"已取得全市場月營收資料：{len(df)} 檔")
    return df

def fetch_and_update_tdcc(price_df: pd.DataFrame, history_path: str = "data/tdcc_history.csv"):
    """一次下載集保結算所全市場（含 ETF）最新一週股權分散表，並累積存檔"""
    os.makedirs(os.path.dirname(history_path), exist_ok=True)
    url = "https://smart.tdcc.com.tw/opendata/getOD.ashx?id=1-5"
    price_map = dict(zip(price_df["stock_id"], price_df["price"]))

    try:
        r = requests.get(url, headers=HEADERS, timeout=45)
        r.raise_for_status()
        tdcc = pd.read_csv(io.StringIO(r.content.decode("utf-8-sig", errors="ignore")))
        tdcc.columns = [c.strip() for c in tdcc.columns]
        date_col, code_col, level_col, people_col, pct_col = (
            tdcc.columns[0], tdcc.columns[1], tdcc.columns[2], tdcc.columns[3], tdcc.columns[5]
        )

        tdcc[code_col] = tdcc[code_col].astype(str).str.strip()
        tdcc = tdcc[tdcc[code_col].isin(price_map.keys())].copy()
        tdcc[level_col] = pd.to_numeric(tdcc[level_col], errors="coerce")
        tdcc[people_col] = pd.to_numeric(tdcc[people_col], errors="coerce").fillna(0)
        tdcc[pct_col] = pd.to_numeric(tdcc[pct_col], errors="coerce").fillna(0)

        snap_rows = []
        tdcc_date = str(tdcc[date_col].iloc[0]).strip() if not tdcc.empty else datetime.today().strftime("%Y%m%d")

        for sid, grp in tdcc.groupby(code_col):
            p = price_map.get(sid, 0)
            big_levels = [12, 13, 14, 15] if p > 100 else [15]
            big_pct = grp[grp[level_col].isin(big_levels)][pct_col].sum()
            total_row = grp[grp[level_col] == 17]
            total_people = int(total_row[people_col].sum()) if not total_row.empty else int(grp[grp[level_col] <= 15][people_col].sum())
            snap_rows.append({
                "tdcc_date": tdcc_date,
                "stock_id": sid,
                "big_pct": round(float(big_pct), 2),
                "total_people": total_people,
            })

        snap_df = pd.DataFrame(snap_rows)
        if os.path.exists(history_path):
            hist_df = pd.read_csv(history_path, dtype={"stock_id": str, "tdcc_date": str})
            hist_df = pd.concat([hist_df, snap_df], ignore_index=True)
            hist_df = hist_df.drop_duplicates(subset=["tdcc_date", "stock_id"], keep="last")
        else:
            hist_df = snap_df

        recent_dates = sorted(hist_df["tdcc_date"].unique())[-16:]
        hist_df = hist_df[hist_df["tdcc_date"].isin(recent_dates)]
        hist_df.to_csv(history_path, index=False, encoding="utf-8-sig")

        chip_summary = []
        for sid, grp in hist_df.sort_values("tdcc_date").groupby("stock_id"):
            bigs = grp["big_pct"].tolist()
            peoples = grp["total_people"].tolist()
            streak = 0
            for i in range(len(bigs) - 1, 0, -1):
                if bigs[i] > bigs[i - 1]:
                    streak += 1
                else:
                    break
            people_down = (len(peoples) >= 2) and (peoples[-1] < peoples[-2])
            chip_summary.append({
                "stock_id": sid,
                "big_pct": bigs[-1],
                "big_streak": streak,
                "people_down": people_down,
            })
        res_df = pd.DataFrame(chip_summary)
        print(f"已更新全市場集保籌碼：{len(res_df)} 檔（資料日 {tdcc_date}）")
        return res_df
    except Exception as e:
        print(f"[警告] 集保籌碼抓取失敗：{e}")
        return pd.DataFrame(columns=["stock_id", "big_pct", "big_streak", "people_down"])

def fetch_market_sentiment():
    try:
        from pytrends.request import TrendReq
        pytrends = TrendReq(hl="zh-TW", tz=-480)
        keywords = ["融資", "入金", "斷頭"]
        pytrends.build_payload(keywords, timeframe="today 3-m", geo="TW")
        df = pytrends.interest_over_time()
        if not df.empty:
            df["total_index"] = df[keywords].sum(axis=1)
            df["ma14"] = df["total_index"].rolling(14).mean()
            latest = df.iloc[-1]
            heat = int(min(100, (latest["total_index"] / max(df["total_index"].max(), 1)) * 100))
            status = "突破14日均線（留意追高）" if latest["total_index"] > latest["ma14"] else "情緒平穩"
            return heat, f"Google Trends 大盤熱度 {heat}｜{status}"
    except Exception:
        pass
    return 52, "大盤情緒指標平穩（預設基準值）"

def percentile_score(series: pd.Series, fill_val=50.0) -> pd.Series:
    s = pd.to_numeric(series, errors="coerce")
    ranks = s.rank(pct=True) * 100.0
    return ranks.fillna(fill_val).clip(5, 98).round(0).astype(int)

def main():
    os.makedirs("output", exist_ok=True)
    today_str = datetime.today().strftime("%Y-%m-%d")

    price_df = fetch_all_prices()
    if price_df.empty:
        print("[錯誤] 無法取得行情資料，保留既有 CSV。")
        return

    val_df = fetch_all_valuation()
    rev_df = fetch_all_revenue()
    chip_df = fetch_and_update_tdcc(price_df)
    market_heat, market_sent_note = fetch_market_sentiment()

    df = price_df.merge(val_df, on="stock_id", how="left")
    df = df.merge(rev_df, on="stock_id", how="left")
    df = df.merge(chip_df, on="stock_id", how="left")

    df["yield_pct"] = df["yield_pct"].fillna(0.0).round(2)
    df["pe_ratio"] = df["pe_ratio"].fillna(0.0).round(2)
    df["pb_ratio"] = df["pb_ratio"].fillna(0.0).round(2)
    df["rev_yoy"] = df["rev_yoy"].fillna(0.0).round(1)
    df["cum_rev_yoy"] = df["cum_rev_yoy"].fillna(0.0).round(1)
    df["big_pct"] = df["big_pct"].fillna(0.0).round(2)
    df["big_streak"] = df["big_streak"].fillna(0).astype(int)
    df["people_down"] = df["people_down"].fillna(False)

    is_etf = df["market"] == "ETF"

    # 1. 技術面
    intraday_pos = np.where(df["high"] > df["low"], (df["price"] - df["low"]) / (df["high"] - df["low"]), 0.5)
    tech_raw = df["change_pct"].clip(-10, 10) * 0.55 + intraday_pos * 25 + np.log1p(df["volume"]) * 1.8
    df["tech"] = percentile_score(pd.Series(tech_raw, index=df.index))

    # 2. 籌碼面
    chip_raw = df["big_pct"] * 0.6 + df["big_streak"] * 12 + np.where(df["people_down"], 10, 0)
    df["chip"] = percentile_score(pd.Series(chip_raw, index=df.index))

    # 3. 基本面（ETF 無月營收/本益比，給予中性基準 65 分，避免被拉低）
    pe_bonus = np.where((df["pe_ratio"] > 0) & (df["pe_ratio"] <= 18), 15, np.where((df["pe_ratio"] > 18) & (df["pe_ratio"] <= 30), 5, -5))
    fund_raw = df["yield_pct"].clip(0, 12) * 8 + df["cum_rev_yoy"].clip(-50, 100) * 0.45 + pe_bonus
    df["fundamental"] = np.where(is_etf, 65, percentile_score(pd.Series(fund_raw, index=df.index)))

    # 4. 多因子
    mf_raw = np.where(
        is_etf,
        df["chip"] * 0.5 + df["tech"] * 0.5,
        df["fundamental"] * 0.4 + df["chip"] * 0.35 + df["tech"] * 0.25
    )
    df["multifactor"] = percentile_score(pd.Series(mf_raw, index=df.index))

    # 5. 情緒面
    vol_pct = percentile_score(np.log1p(df["volume"]))
    df["sentiment"] = (market_heat * 0.5 + vol_pct * 0.35 + (df["change_pct"].clip(0, 10) * 2.5)).clip(15, 95).round(0).astype(int)

    # 6. 事件面（ETF 預設中性 60 分）
    df["event"] = np.where(is_etf, 60, np.where(df["rev_yoy"] >= 20, 85, np.where(df["rev_yoy"] <= -10, 35, 60)))

    df["date"] = today_str
    df["note_tech"] = df.apply(lambda r: f"當日漲跌 {r['change_pct']:+.2f}%｜成交量 {r['volume']:,} 張", axis=1)
    df["note_chip"] = df.apply(
        lambda r: f"大戶持股 {r['big_pct']:.1f}%｜連增 {r['big_streak']} 週" + ("｜散戶人數減少" if r["people_down"] else ""),
        axis=1,
    )
    df["note_fundamental"] = df.apply(
        lambda r: "ETF 標的無單一公司財報與月營收（採中性基準 65 分，建議觀察技術與籌碼面）"
        if r["market"] == "ETF"
        else f"殖利率 {r['yield_pct']:.2f}%｜本益比 {r['pe_ratio']:.1f}｜累計營收年增 {r['cum_rev_yoy']:+.1f}%",
        axis=1,
    )
    df["note_multifactor"] = df.apply(
        lambda r: f"全市場截面多因子百分位評分 {r['multifactor']} 分",
        axis=1,
    )
    df["note_sentiment"] = df.apply(
        lambda r: f"{market_sent_note}｜個股交投熱度 {r['sentiment']}" + ("（留意短線過熱）" if r["sentiment"] >= 80 else ""),
        axis=1,
    )
    df["note_event"] = df.apply(
        lambda r: "ETF 標的無月營收公告（中性）"
        if r["market"] == "ETF"
        else f"最新月營收年增 {r['rev_yoy']:+.1f}%" + ("（利多標記 ≥20%）" if r["rev_yoy"] >= 20 else ("（利空警示 ≤-10%）" if r["rev_yoy"] <= -10 else "（中性）")),
        axis=1,
    )

    out_cols = [
        "date", "stock_id", "stock_name", "market", "price", "change_pct", "yield_pct", "big_streak",
        "tech", "chip", "fundamental", "multifactor", "sentiment", "event",
        "note_tech", "note_chip", "note_fundamental", "note_multifactor", "note_sentiment", "note_event",
    ]
    out_path = os.path.join("output", "dashboard_signals.csv")
    df[out_cols].to_csv(out_path, index=False, encoding="utf-8-sig")
    print(f"完成！已成功輸出全市場 {len(df)} 檔（含 ETF）至 {out_path}")

if __name__ == "__main__":
    main()
