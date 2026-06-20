import os
import tushare as ts
import pandas as pd
import json
from datetime import datetime, timedelta

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "capital_raw_data")

# 初始化
ts.set_token('474912a1549b5d7e04acd729ba06cb5880a9e3624e1eaea0f301ecee')
pro = ts.pro_api()

# ===== 板块配置 =====
KEY_PLATES_ETF = {
    '半导体': {'etf': '512480.SH'},
    '新能源': {'etf': '515030.SH'},
    '算力/AI': {'etf': '159851.SZ'},
    '机器人': {'etf': '159770.SZ'},
    '科创50': {'etf': '588000.SH'},
    '银行': {'etf': '512800.SH'},
    '消费': {'etf': '159928.SZ'},
    '医药': {'etf': '512010.SH'},
    '创业板指': {'etf': '159915.SZ'},
    '上证50': {'etf': '510050.SH'},
    '中证1000': {'etf': '512100.SH'},
    '沪深300': {'etf': '510300.SH'},
}


def get_etf_data(etf_code, start_date, end_date):
    """使用 fund_nav 获取ETF净值数据"""
    try:
        df = pro.fund_nav(ts_code=etf_code, start_date=start_date, end_date=end_date)

        if df.empty:
            return pd.DataFrame()

        df = df.sort_values('nav_date')
        df['trade_date'] = df['nav_date'].astype(str)

        # 使用 unit_nav 作为净值
        df['close'] = df['unit_nav']
        df['open'] = df['unit_nav']
        df['high'] = df['unit_nav']
        df['low'] = df['unit_nav']
        df['vol'] = 0
        df['amount'] = 0

        # 计算涨跌幅
        df['pct_chg'] = round(df['unit_nav'].pct_change() * 100, 3)

        return df[['trade_date', 'open', 'high', 'low', 'close', 'vol', 'amount', 'pct_chg']]

    except Exception as e:
        print(f"  ⚠️ {etf_code} 获取失败: {e}")
        return pd.DataFrame()


def get_benchmark_data(start_date, end_date):
    """获取上证指数数据"""
    try:
        df = pro.index_daily(ts_code='000001.SH', start_date=start_date, end_date=end_date)
        if df.empty:
            return pd.DataFrame()
        df = df.sort_values('trade_date')
        df['trade_date'] = df['trade_date'].astype(str)
        return df[['trade_date', 'open', 'high', 'low', 'close', 'vol', 'amount', 'pct_chg']]
    except Exception as e:
        print(f"  ⚠️ 获取上证指数失败: {e}")
        return pd.DataFrame()


def fetch_plates_data(end_date, lookback_days=120):
    """获取所有板块原始数据"""
    start_date = (datetime.strptime(end_date, '%Y%m%d') - timedelta(days=lookback_days)).strftime('%Y%m%d')

    result = {}

    # 获取各ETF数据
    for name, info in KEY_PLATES_ETF.items():
        print(f"获取 {name} ...")
        df = get_etf_data(info['etf'], start_date, end_date)
        if df.empty:
            print(f"  ⚠️ {name} 无数据，跳过")
            continue

        # 转换为JSON兼容格式
        df_slim = df.copy()
        for col in ['open', 'high', 'low', 'close', 'vol', 'amount', 'pct_chg']:
            df_slim[col] = df_slim[col].astype(float).round(3)

        result[name] = {
            'etf_code': info['etf'],
            'data': df_slim.to_dict('records')
        }
        print(f"  ✅ {name} 获取 {len(df_slim)} 条数据")

    # 获取上证指数
    print("获取 上证指数 ...")
    bench_df = get_benchmark_data(start_date, end_date)
    if not bench_df.empty:
        for col in ['open', 'high', 'low', 'close', 'vol', 'amount', 'pct_chg']:
            bench_df[col] = bench_df[col].astype(float).round(3)
        result['_benchmark'] = {
            'name': '上证指数',
            'code': '000001.SH',
            'data': bench_df.to_dict('records')
        }
        print(f"  ✅ 上证指数 获取 {len(bench_df)} 条数据")

    return result


# ===== 执行 =====
if __name__ == "__main__":
    data = fetch_plates_data('20260619')

    # 保存为JSON（存到 capital_raw_data 目录）
    os.makedirs(DATA_DIR, exist_ok=True)
    out_path = os.path.join(DATA_DIR, 'plates_data.json')
    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    print("\n" + "=" * 50)
    print(f"✅ 数据已保存至 {out_path}")
    print(f"📊 共 {len(data)} 个数据对象")

    for name, info in data.items():
        if name == '_benchmark':
            continue
        print(f"  · {name}: {len(info['data'])} 条")
