import tushare as ts
import pandas as pd
import json
import os
from datetime import datetime, timedelta
from typing import Optional, Dict, List, Any

ts.set_token('474912a1549b5d7e04acd729ba06cb5880a9e3624e1eaea0f301ecee')
pro = ts.pro_api()

# 输出到 stock_picker 目录，供 stock_scanner.py 直接读取
OUTPUT_PATH = os.path.join(os.path.dirname(__file__), '..', 'stock_picker', 'a_stock_list_basic.json')

# 选股过滤配置（None 表示不限制）
FILTER_CONFIG = {
    'min_total_mv_yi': 100,        # 最小总市值（亿元），降低门槛保留成长股
    'min_circ_mv_yi': 30,         # 最小流通市值（亿元），确保基本流动性
    'max_pe_ttm': None,           # 不限制PE上限（保留高成长科技股）
    'min_pe_ttm': None,           # 不限制PE下限（保留亏损但有潜力的科技股）
    'max_pb': None,               # 不限制PB（科技股轻资产PB天然高）
    'min_turnover_rate': 0.1,     # 最小换手率（%），排除僵尸股
    'max_turnover_rate': 50,      # 最大换手率（%），排除过度炒作
    'exclude_st': True,           # 是否排除ST股
    'exclude_suspend': True,      # 是否排除疑似停牌股（换手率为0）
}


def get_latest_trade_date(days_back: int = 10) -> str:
    """获取最近一个交易日日期"""
    end = datetime.now().strftime('%Y%m%d')
    start = (datetime.now() - timedelta(days=days_back)).strftime('%Y%m%d')
    df = pro.trade_cal(exchange='SSE', is_open='1', start_date=start, end_date=end)
    if df is not None and not df.empty:
        return df.sort_values('cal_date').iloc[-1]['cal_date']
    return end


def get_market_snapshot(trade_date: str) -> pd.DataFrame:
    """获取指定交易日全市场行情快照（PE、市值、换手率等）"""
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


def safe_float(val) -> Optional[float]:
    """安全获取浮点数，处理None和NaN"""
    if val is None:
        return None
    if isinstance(val, float) and pd.isna(val):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    return None


def check_pe_filter(pe_ttm: Optional[float], config: Dict) -> bool:
    """检查PE过滤条件"""
    if pe_ttm is None:
        return True  # 无数据默认通过

    min_pe = config.get('min_pe_ttm')
    max_pe = config.get('max_pe_ttm')

    # PE不能为负（亏损股）—— 这是硬性要求，除非配置明确允许
    if pe_ttm <= 0:
        return False

    if min_pe is not None and pe_ttm < min_pe:
        return False
    if max_pe is not None and pe_ttm > max_pe:
        return False
    return True


def check_pb_filter(pb: Optional[float], config: Dict) -> bool:
    """检查PB过滤条件"""
    if pb is None:
        return True  # 无数据默认通过

    max_pb = config.get('max_pb')

    # PB不能为负（通常意味着资不抵债）
    if pb <= 0:
        return False

    if max_pb is not None and pb > max_pb:
        return False
    return True


def check_turnover_filter(turnover_rate: Optional[float], config: Dict) -> bool:
    """检查换手率过滤条件"""
    if turnover_rate is None:
        return False  # 无数据则过滤

    min_turnover = config.get('min_turnover_rate')
    max_turnover = config.get('max_turnover_rate')

    # 换手率为0或极低，可能是停牌或僵尸股
    if turnover_rate <= 0:
        return False

    if min_turnover is not None and turnover_rate < min_turnover:
        return False
    if max_turnover is not None and turnover_rate > max_turnover:
        return False
    return True


def filter_quality_stocks(item: Dict, config: Dict) -> bool:
    """筛选优质股票"""

    # 1. 排除ST股
    if config.get('exclude_st', True) and item['status']['is_st']:
        return False

    market_data = item.get('market_data')
    if not market_data:
        return False

    # 2. 检查总市值
    total_mv_yi = market_data.get('total_mv_yi')
    if total_mv_yi is None:
        return False
    min_mv = config.get('min_total_mv_yi')
    if min_mv is not None and total_mv_yi < min_mv:
        return False

    # 3. 检查流通市值
    circ_mv_yi = market_data.get('circ_mv_yi')
    if circ_mv_yi is None:
        return False
    min_circ = config.get('min_circ_mv_yi')
    if min_circ is not None and circ_mv_yi < min_circ:
        return False

    # 4. 检查PE
    pe_ttm = market_data.get('pe_ttm')
    if not check_pe_filter(pe_ttm, config):
        return False

    # 5. 检查PB
    pb = market_data.get('pb')
    if not check_pb_filter(pb, config):
        return False

    # 6. 检查换手率
    turnover_rate = market_data.get('turnover_rate')
    if not check_turnover_filter(turnover_rate, config):
        return False

    return True


def build_stock_item(row: pd.Series, market_data: pd.Series = None, trade_date: str = None) -> Dict:
    """构建单只股票的完整数据结构"""
    ts_code = row['ts_code']
    is_st = 'ST' in str(row['name']) or '*ST' in str(row['name'])

    item = {
        "stock_code": row['symbol'],
        "stock_name": row['name'],
        "ts_code": ts_code,
        "exchange": row['exchange'],
        "market": row['market'] if pd.notna(row['market']) else "",
        "area": row['area'] if pd.notna(row['area']) else "",
        "industry": row['industry'] if pd.notna(row['industry']) else "",
        "list_date": row['list_date'] if pd.notna(row['list_date']) else "",
        "status": {
            "is_st": is_st,
        },
    }

    # 添加市场数据
    if market_data is not None and ts_code in market_data.index:
        m = market_data.loc[ts_code]

        total_mv = safe_float(m.get('total_mv'))  # 万元
        circ_mv = safe_float(m.get('circ_mv'))    # 万元

        item["market_data"] = {
            "trade_date": trade_date,
            "close": safe_float(m.get('close')),
            "pe": safe_float(m.get('pe')),
            "pe_ttm": safe_float(m.get('pe_ttm')),
            "pb": safe_float(m.get('pb')),
            "ps_ttm": safe_float(m.get('ps_ttm')),
            "total_mv": total_mv,
            "total_mv_yi": round(total_mv / 10000, 2) if total_mv else None,
            "circ_mv": circ_mv,
            "circ_mv_yi": round(circ_mv / 10000, 2) if circ_mv else None,
            "turnover_rate": safe_float(m.get('turnover_rate')),
            "volume_ratio": safe_float(m.get('volume_ratio')),
        }
    else:
        item["market_data"] = None

    return item


def print_statistics(stock_list: List[Dict]) -> None:
    """输出统计信息"""
    if not stock_list:
        print("⚠️  没有股票数据可供统计")
        return

    total = len(stock_list)

    # 市值区间分布
    mv_ranges = {
        '超大市值 (>1000亿)': 0,
        '大市值 (500-1000亿)': 0,
        '中市值 (100-500亿)': 0,
        '中小市值 (50-100亿)': 0,
        '小市值 (20-50亿)': 0,
        '微小市值 (<20亿)': 0,
    }

    for stock in stock_list:
        mv = stock.get('market_data', {}).get('total_mv_yi', 0) or 0
        if mv >= 1000:
            mv_ranges['超大市值 (>1000亿)'] += 1
        elif mv >= 500:
            mv_ranges['大市值 (500-1000亿)'] += 1
        elif mv >= 100:
            mv_ranges['中市值 (100-500亿)'] += 1
        elif mv >= 50:
            mv_ranges['中小市值 (50-100亿)'] += 1
        elif mv >= 20:
            mv_ranges['小市值 (20-50亿)'] += 1
        else:
            mv_ranges['微小市值 (<20亿)'] += 1

    print("\n📊 市值区间分布:")
    for range_name, count in mv_ranges.items():
        if count > 0:
            print(f"  {range_name}: {count:4d}只 ({count/total*100:5.1f}%)")

    # 行业分布（前10）
    industry_count = {}
    for stock in stock_list:
        industry = stock.get('industry', '未知')
        industry_count[industry] = industry_count.get(industry, 0) + 1

    print("\n📊 行业分布（前10）:")
    sorted_industries = sorted(industry_count.items(), key=lambda x: x[1], reverse=True)[:10]
    for industry, count in sorted_industries:
        print(f"  {industry}: {count:4d}只 ({count/total*100:5.1f}%)")

    # PE区间分布（如果有数据）
    pe_values = []
    for stock in stock_list:
        pe = stock.get('market_data', {}).get('pe_ttm')
        if pe and pe > 0 and pe < 1000:  # 过滤异常值
            pe_values.append(pe)

    if pe_values:
        pe_values.sort()
        print(f"\n📊 PE（TTM）分布:")
        print(f"  均值: {sum(pe_values)/len(pe_values):.1f}")
        print(f"  中位数: {pe_values[len(pe_values)//2]:.1f}")
        print(f"  最小: {min(pe_values):.1f}")
        print(f"  最大: {max(pe_values):.1f}")


def get_a_share_list_basic() -> tuple[List[Dict], str]:
    """获取A股股票列表，合并基本信息与最新市场行情，并筛选优质股票"""

    # 1. 获取股票基础信息
    print("正在获取股票基础信息...")
    df_basic = pro.stock_basic(
        list_status='L',
        fields='ts_code,symbol,name,area,industry,market,exchange,list_date'
    )
    print(f"✓ 获取到 {len(df_basic)} 只上市股票")

    # 2. 获取市场行情数据
    trade_date = get_latest_trade_date()
    df_market = get_market_snapshot(trade_date)
    has_market = not df_market.empty

    # 3. 构建完整股票列表
    all_stocks = []
    for _, row in df_basic.iterrows():
        item = build_stock_item(row, df_market if has_market else None, trade_date)
        all_stocks.append(item)

    # 4. 筛选优质股票
    print(f"\n正在筛选优质股票...")
    print(f"  过滤条件: 市值>={FILTER_CONFIG['min_total_mv_yi']}亿, 流通市值>={FILTER_CONFIG['min_circ_mv_yi']}亿, 换手率 {FILTER_CONFIG['min_turnover_rate']}-{FILTER_CONFIG['max_turnover_rate']}%")
    if FILTER_CONFIG.get('max_pe_ttm') is None:
        print(f"  PE限制: 无上限（保留高成长股）")
    else:
        print(f"  PE限制: <= {FILTER_CONFIG['max_pe_ttm']}")
    if FILTER_CONFIG.get('max_pb') is None:
        print(f"  PB限制: 无上限（保留轻资产科技股）")
    else:
        print(f"  PB限制: <= {FILTER_CONFIG['max_pb']}")

    filtered_stocks = [s for s in all_stocks if filter_quality_stocks(s, FILTER_CONFIG)]

    print(f"\n✓ 筛选后剩余 {len(filtered_stocks)} 只优质股票（过滤掉 {len(all_stocks) - len(filtered_stocks)} 只）")

    # 5. 按总市值排序（从大到小）
    filtered_stocks.sort(
        key=lambda x: x.get('market_data', {}).get('total_mv_yi', 0) or 0,
        reverse=True
    )

    return filtered_stocks, trade_date


# ========== 执行主程序 ==========
if __name__ == "__main__":

    print("=" * 60)
    print("🚀 A股优质股票筛选器")
    print("=" * 60)

    # 执行筛选
    stock_list, trade_date = get_a_share_list_basic()

    print(f"\n{'='*60}")
    print(f"✅ 最终输出 {len(stock_list)} 只优质股票，行情日期: {trade_date}")

    # 保存到文件
    out_path = os.path.abspath(OUTPUT_PATH)
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with open(out_path, 'w', encoding='utf-8') as f:
        json.dump(stock_list, f, ensure_ascii=False, indent=2)
    print(f"✓ 已保存至: {out_path}")
    print("=" * 60)

    # 输出统计信息
    print_statistics(stock_list)

    print("\n" + "=" * 60)
    print("✅ 筛选完成！")
    print("=" * 60)
