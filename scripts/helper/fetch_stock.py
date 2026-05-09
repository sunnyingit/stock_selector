import tushare as ts
import pandas as pd
import json
import os
from datetime import datetime, timedelta

ts.set_token('474912a1549b5d7e04acd729ba06cb5880a9e3624e1eaea0f301ecee')
pro = ts.pro_api()

# 输出到 stock_picker 目录，供 stock_scanner.py 直接读取
OUTPUT_PATH = os.path.join(os.path.dirname(__file__), '..', 'stock_picker', 'a_stock_list_basic.json')


def get_latest_trade_date() -> str:
    """获取最近一个交易日日期"""
    end = datetime.now().strftime('%Y%m%d')
    start = (datetime.now() - timedelta(days=10)).strftime('%Y%m%d')
    df = pro.trade_cal(exchange='SSE', is_open='1', start_date=start, end_date=end)
    if df is not None and not df.empty:
        return df.sort_values('cal_date').iloc[-1]['cal_date']
    return end


def get_market_snapshot(trade_date: str) -> pd.DataFrame:
    """
    获取指定交易日全市场行情快照（PE、市值、换手率等）。
    需要 2000+ 积分。
    """
    print(f"  正在获取 {trade_date} 市场行情数据...")
    df = pro.daily_basic(
        trade_date=trade_date,
        fields='ts_code,close,pe,pe_ttm,pb,ps_ttm,total_mv,circ_mv,turnover_rate,volume_ratio'
    )
    if df is None or df.empty:
        print("  ⚠️  市场行情数据为空")
        return pd.DataFrame()
    print(f"  ✓ 获取到 {len(df)} 条行情数据")
    return df.set_index('ts_code')


def get_a_share_list_basic():
    """
    获取A股股票列表，合并基本信息与最新市场行情（PE、市值等）。
    """
    print("正在获取股票基础信息...")
    df_basic = pro.stock_basic(
        list_status='L',
        fields='ts_code,symbol,name,area,industry,market,exchange,list_date'
    )
    print(f"✓ 获取到 {len(df_basic)} 只上市股票")

    trade_date = get_latest_trade_date()
    df_market = get_market_snapshot(trade_date)
    has_market = not df_market.empty

    result = []
    for _, row in df_basic.iterrows():
        ts_code  = row['ts_code']
        is_st    = 'ST' in str(row['name']) or '*ST' in str(row['name'])

        item = {
            "stock_code":  row['symbol'],
            "stock_name":  row['name'],
            "ts_code":     ts_code,
            "exchange":    row['exchange'],
            "market":      row['market'] if pd.notna(row['market']) else "",
            "area":        row['area']   if pd.notna(row['area'])   else "",
            "industry":    row['industry'] if pd.notna(row['industry']) else "",
            "list_date":   row['list_date'] if pd.notna(row['list_date']) else "",
            "status": {
                "is_st": is_st,
            },
        }

        if has_market and ts_code in df_market.index:
            m = df_market.loc[ts_code]

            def v(col):
                val = m.get(col)
                return None if val is None or (isinstance(val, float) and pd.isna(val)) else val

            total_mv = v('total_mv')   # 万元
            circ_mv  = v('circ_mv')    # 万元

            item["market_data"] = {
                "trade_date":    trade_date,
                "close":         v('close'),
                "pe":            v('pe'),
                "pe_ttm":        v('pe_ttm'),
                "pb":            v('pb'),
                "ps_ttm":        v('ps_ttm'),
                "total_mv":      total_mv,                                          # 万元
                "total_mv_yi":   round(total_mv / 10000, 2) if total_mv else None, # 亿元
                "circ_mv":       circ_mv,
                "circ_mv_yi":    round(circ_mv  / 10000, 2) if circ_mv  else None,
                "turnover_rate": v('turnover_rate'),
                "volume_ratio":  v('volume_ratio'),
            }
        else:
            item["market_data"] = None

        result.append(item)

    return result, trade_date


# ── 执行 ──
stock_list, trade_date = get_a_share_list_basic()
print(f"\n✓ 共 {len(stock_list)} 只股票，行情日期: {trade_date}")

out_path = os.path.abspath(OUTPUT_PATH)
os.makedirs(os.path.dirname(out_path), exist_ok=True)
with open(out_path, 'w', encoding='utf-8') as f:
    json.dump(stock_list, f, ensure_ascii=False, indent=2)
print(f"✓ 已保存至: {out_path}")
