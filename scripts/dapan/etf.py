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
# ===== 板块ETF配置（完整版）=====
# 选取每个赛道规模最大、流动性最好的ETF作为代表
KEY_PLATES_ETF = {
    # ===== 科技成长（核心赛道） =====
    '半导体': {'etf': '512480.SH'},
    '芯片': {'etf': '159995.SZ'},
    '科创50': {'etf': '588000.SH'},

    # ===== 新能源（长期赛道） =====
    '新能源': {'etf': '515030.SH'},
    '光伏': {'etf': '515790.SH'},
    '储能': {'etf': '159917.SZ'},

    # ===== AI产业链（当前主线） =====
    '算力/AI': {'etf': '159851.SZ'},
    '通信': {'etf': '515050.SH'},
    '人工智能': {'etf': '515070.SH'},
    '软件': {'etf': '515230.SH'},

    # ===== 高端制造 =====
    '军工': {'etf': '512660.SH'},
    '航天航空': {'etf': '512670.SH'},
    '国防军工': {'etf': '512710.SH'},
    '机器人': {'etf': '159770.SZ'},

    # ===== 大金融 =====
    '证券': {'etf': '512880.SH'},
    '保险': {'etf': '167301.SZ'},
    '银行': {'etf': '512800.SH'},

    # ===== 核心消费 =====
    '消费': {'etf': '159928.SZ'},
    '医药': {'etf': '512010.SH'},
    '创新药': {'etf': '159992.SZ'},
    '医疗': {'etf': '512170.SH'},
    '红利': {'etf': '515180.SH'},

    # ===== 电力相关 =====
    '电力': {'etf': '159611.SZ'},
    '电力设备': {'etf': '561680.SH'},

    # ===== 资源周期 =====
    '煤炭': {'etf': '515220.SH'},
    '有色': {'etf': '512400.SH'},
    '化工': {'etf': '516020.SH'},
    '钢铁': {'etf': '515210.SH'},
    '稀土': {'etf': '516780.SH'},

    # ===== 港股/跨境/避险 =====
    '恒生科技': {'etf': '513180.SH'},
    '恒生互联': {'etf': '513330.SH'},
    '纳斯达克': {'etf': '513100.SH'},
    '国债': {'etf': '511010.SH'},

    # ===== 风格基准 =====
    '创业板指': {'etf': '159915.SZ'},
    '上证50': {'etf': '510050.SH'},
    '中证1000': {'etf': '512100.SH'},

    # ===== 沪深300系列（全部9只） =====
    '沪深300(华泰柏瑞)': {'etf': '510300.SH'},
    '沪深300(嘉实)': {'etf': '159919.SZ'},
    '沪深300(华夏)': {'etf': '510330.SH'},
    '沪深300(南方)': {'etf': '159925.SZ'},
    '沪深300(泰康)': {'etf': '515380.SH'},
    '沪深300(易方达)': {'etf': '510310.SH'},
    '沪深300(广发)': {'etf': '159673.SZ'},
    '沪深300(国泰)': {'etf': '561300.SH'},
    '沪深300(国联安)': {'etf': '515660.SH'},
}

def get_etf_data(etf_code, start_date, end_date):
    """使用 fund_daily 获取ETF二级市场行情（含真实成交量）"""
    try:
        df = pro.fund_daily(
            ts_code=etf_code, start_date=start_date, end_date=end_date,
            fields='ts_code,trade_date,open,high,low,close,vol,amount,pct_chg'
        )

        if df is None or df.empty:
            print(f"  ⚠️ {etf_code} fund_daily 无数据，尝试 fund_nav 降级...")
            return _get_etf_nav_fallback(etf_code, start_date, end_date)

        df = df.sort_values('trade_date').reset_index(drop=True)
        df['trade_date'] = df['trade_date'].astype(str)
        for col in ['open', 'high', 'low', 'close', 'vol', 'amount', 'pct_chg']:
            df[col] = pd.to_numeric(df[col], errors='coerce').fillna(0)

        return df[['trade_date', 'open', 'high', 'low', 'close', 'vol', 'amount', 'pct_chg']]

    except Exception as e:
        print(f"  ⚠️ {etf_code} 获取失败: {e}")
        return pd.DataFrame()


def _get_etf_nav_fallback(etf_code, start_date, end_date):
    """降级：用 fund_nav 净值数据（无成交量）"""
    try:
        df = pro.fund_nav(ts_code=etf_code, start_date=start_date, end_date=end_date)
        if df is None or df.empty:
            return pd.DataFrame()
        df = df.sort_values('nav_date').reset_index(drop=True)
        df['trade_date'] = df['nav_date'].astype(str)
        df['close']      = pd.to_numeric(df['unit_nav'], errors='coerce')
        df['open']       = df['close']
        df['high']       = df['close']
        df['low']        = df['close']
        df['vol']        = 0.0   # 无成交量数据
        df['amount']     = 0.0
        df['pct_chg']    = round(df['close'].pct_change() * 100, 3)
        return df[['trade_date', 'open', 'high', 'low', 'close', 'vol', 'amount', 'pct_chg']]
    except Exception as e:
        print(f"  ⚠️ {etf_code} fund_nav 降级也失败: {e}")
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
