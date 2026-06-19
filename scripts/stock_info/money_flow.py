import tushare as ts
import pandas as pd
import json
import os
import numpy as np
from datetime import datetime, timedelta

# 初始化接口（请替换为你的 token）
ts.set_token('474912a1549b5d7e04acd729ba06cb5880a9e3624e1eaea0f301ecee')
pro = ts.pro_api()

def ensure_directory(directory):
    """确保目录存在"""
    if not os.path.exists(directory):
        os.makedirs(directory)
        print(f"✓ 创建目录: {directory}")

def get_stock_moneyflow(ts_code, days=15):
    """
    获取指定股票的资金流向数据
    :param ts_code: 股票代码（如 '000001.SZ' 或 '601318.SH'）
    :param days: 获取天数（默认15天）
    :return: 资金流向DataFrame
    """
    # 计算开始日期
    end_date = datetime.now().strftime('%Y%m%d')
    start_date = (datetime.now() - timedelta(days=days+10)).strftime('%Y%m%d')

    print(f"\n正在获取 {ts_code} 最近{days}天的资金流向数据...")

    try:
        # 使用 moneyflow_dc 接口获取个股资金流向 [citation:2]
        # 需要5000积分
        df = pro.moneyflow_dc(
            ts_code=ts_code,
            start_date=start_date,
            end_date=end_date,
            fields=[
                'trade_date', 'ts_code', 'name', 'pct_change', 'close',
                'net_amount', 'net_amount_rate',           # 主力净流入
                'buy_elg_amount', 'buy_elg_amount_rate',   # 超大单
                'buy_lg_amount', 'buy_lg_amount_rate',     # 大单
                'buy_md_amount', 'buy_md_amount_rate',     # 中单
                'buy_sm_amount', 'buy_sm_amount_rate'      # 小单
            ]
        )

        if df is not None and not df.empty:
            # 按交易日期排序
            df = df.sort_values('trade_date', ascending=False)
            # 取最近N天
            df = df.head(days)
            print(f"   ✓ 获取到 {len(df)} 条数据")
            return df
        else:
            print("   ⚠️ 未获取到数据")
            return pd.DataFrame()

    except Exception as e:
        print(f"   ❌ 获取失败: {e}")
        print("   提示：moneyflow_dc 接口需要5000积分，请确认积分是否足够")
        return pd.DataFrame()

def get_stock_moneyflow_alternative(ts_code, days=15):
    """
    备选方案：使用 moneyflow 接口获取个股资金流向（较早数据）[citation:1]
    :param ts_code: 股票代码
    :param days: 获取天数
    :return: 资金流向DataFrame
    """
    end_date = datetime.now().strftime('%Y%m%d')
    start_date = (datetime.now() - timedelta(days=days+10)).strftime('%Y%m%d')

    print(f"\n正在使用备选接口获取 {ts_code} 资金流向数据...")

    try:
        df = pro.moneyflow(
            ts_code=ts_code,
            start_date=start_date,
            end_date=end_date,
            fields=[
                'trade_date', 'ts_code', 'buy_sm_amount', 'sell_sm_amount',
                'buy_md_amount', 'sell_md_amount', 'buy_lg_amount', 'sell_lg_amount',
                'buy_elg_amount', 'sell_elg_amount', 'net_mf_amount'
            ]
        )

        if df is not None and not df.empty:
            # 计算净额
            df['net_sm_amount'] = df['buy_sm_amount'] - df['sell_sm_amount']  # 小单净额
            df['net_md_amount'] = df['buy_md_amount'] - df['sell_md_amount']  # 中单净额
            df['net_lg_amount'] = df['buy_lg_amount'] - df['sell_lg_amount']  # 大单净额
            df['net_elg_amount'] = df['buy_elg_amount'] - df['sell_elg_amount']  # 超大单净额

            df = df.sort_values('trade_date', ascending=False)
            df = df.head(days)
            print(f"   ✓ 获取到 {len(df)} 条数据")
            return df
        else:
            print("   ⚠️ 未获取到数据")
            return pd.DataFrame()

    except Exception as e:
        print(f"   ❌ 获取失败: {e}")
        return pd.DataFrame()

def analyze_period_moneyflow(df, period_days):
    """
    分析指定周期的资金流向
    :param df: 资金流向DataFrame
    :param period_days: 周期天数（1,3,7,15）
    :return: 分析结果字典
    """
    if df is None or df.empty:
        return None

    # 取最近period_days天数据
    period_df = df.head(period_days)
    if len(period_df) == 0:
        return None

    # 计算各指标累计
    total_net_amount = period_df['net_amount'].sum() if 'net_amount' in period_df.columns else 0

    # 计算各类型资金净额累计
    buy_elg_total = period_df['buy_elg_amount'].sum() if 'buy_elg_amount' in period_df.columns else 0
    buy_lg_total = period_df['buy_lg_amount'].sum() if 'buy_lg_amount' in period_df.columns else 0
    buy_md_total = period_df['buy_md_amount'].sum() if 'buy_md_amount' in period_df.columns else 0
    buy_sm_total = period_df['buy_sm_amount'].sum() if 'buy_sm_amount' in period_df.columns else 0

    # 计算涨跌幅统计
    pct_changes = period_df['pct_change'].tolist() if 'pct_change' in period_df.columns else []

    # 统计正负天数
    positive_days = len(period_df[period_df['net_amount'] > 0]) if 'net_amount' in period_df.columns else 0
    negative_days = len(period_df[period_df['net_amount'] < 0]) if 'net_amount' in period_df.columns else 0

    result = {
        "period_days": period_days,
        "data_days": len(period_df),
        "start_date": period_df.iloc[-1]['trade_date'] if len(period_df) > 0 else None,
        "end_date": period_df.iloc[0]['trade_date'] if len(period_df) > 0 else None,
        "moneyflow_summary": {
            "total_net_amount": float(total_net_amount),
            "total_net_amount_yi": round(float(total_net_amount) / 10000, 2),  # 转换为亿元
            "avg_daily_net_amount": round(float(total_net_amount) / len(period_df) / 10000, 2),
            "positive_days": positive_days,
            "negative_days": negative_days,
            "net_flow_trend": "净流入" if total_net_amount > 0 else "净流出"
        },
        "capital_type": {
            "super_large_order": {  # 超大单
                "total_amount": float(buy_elg_total),
                "total_amount_yi": round(float(buy_elg_total) / 10000, 2),
                "description": "超大单净额（>100万）"
            },
            "large_order": {  # 大单
                "total_amount": float(buy_lg_total),
                "total_amount_yi": round(float(buy_lg_total) / 10000, 2),
                "description": "大单净额（20-100万）"
            },
            "medium_order": {  # 中单
                "total_amount": float(buy_md_total),
                "total_amount_yi": round(float(buy_md_total) / 10000, 2),
                "description": "中单净额（5-20万）"
            },
            "small_order": {  # 小单
                "total_amount": float(buy_sm_total),
                "total_amount_yi": round(float(buy_sm_total) / 10000, 2),
                "description": "小单净额（<5万）"
            }
        },
        "price_performance": {
            "total_pct_change": round(sum(pct_changes), 2) if pct_changes else None,
            "avg_pct_change": round(sum(pct_changes) / len(pct_changes), 2) if pct_changes else None,
            "positive_pct_days": len([p for p in pct_changes if p > 0]) if pct_changes else 0,
            "negative_pct_days": len([p for p in pct_changes if p < 0]) if pct_changes else 0
        },
        "daily_data": period_df[['trade_date', 'pct_change', 'close', 'net_amount', 'net_amount_rate']].to_dict(orient='records') if 'pct_change' in period_df.columns else []
    }

    return result

def get_stock_info(ts_code):
    """
    获取股票基本信息
    :param ts_code: 股票代码
    :return: 股票信息字典
    """
    try:
        df = pro.stock_basic(ts_code=ts_code, fields='ts_code,symbol,name,industry,market,exchange')
        if df is not None and not df.empty:
            return {
                "ts_code": df.iloc[0]['ts_code'],
                "symbol": df.iloc[0]['symbol'],
                "name": df.iloc[0]['name'],
                "industry": df.iloc[0]['industry'] if pd.notna(df.iloc[0]['industry']) else "未知",
                "market": df.iloc[0]['market'] if pd.notna(df.iloc[0]['market']) else "未知",
                "exchange": df.iloc[0]['exchange']
            }
    except Exception as e:
        print(f"获取股票信息失败: {e}")
    return None

def save_analysis_to_json(data, directory="stock_moneyflow_analysis"):
    """保存分析结果到JSON文件"""
    ensure_directory(directory)

    ts_code = data.get('stock_info', {}).get('ts_code', '').replace('.', '')
    filename = f"{ts_code}_moneyflow_analysis_{datetime.now().strftime('%Y%m%d')}.json"
    filepath = os.path.join(directory, filename)

    with open(filepath, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    print(f"\n✓ 分析结果已保存至: {filepath}")
    return filepath

def print_analysis_report(stock_info, analyses):
    """打印分析报告"""
    print("\n" + "="*90)
    print(f"【{stock_info['name']}({stock_info['symbol']}) 资金流向分析报告】")
    print("="*90)
    print(f"所属行业: {stock_info['industry']}")
    print(f"所属板块: {stock_info['market']}")
    print(f"分析时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

    for period in [1, 3, 7, 15]:
        analysis = analyses.get(period)
        if not analysis:
            continue

        print("\n" + "-"*90)
        print(f"【{period}天资金流向统计】")
        print("-"*90)

        summary = analysis['moneyflow_summary']
        capital = analysis['capital_type']
        price = analysis['price_performance']

        print(f"统计周期: {analysis['start_date']} 至 {analysis['end_date']}")
        print(f"有效天数: {analysis['data_days']} 天")

        # 主力资金流向
        print(f"\n📊 主力资金流向:")
        print(f"   累计净流入: {summary['total_net_amount_yi']:>8.2f} 亿元")
        print(f"   日均净流入: {summary['avg_daily_net_amount']:>8.2f} 亿元")
        print(f"   净流入天数: {summary['positive_days']} 天")
        print(f"   净流出天数: {summary['negative_days']} 天")
        print(f"   整体趋势: {summary['net_flow_trend']}")

        # 各类型资金明细
        print(f"\n💰 各类型资金明细:")
        print(f"   超大单: {capital['super_large_order']['total_amount_yi']:>8.2f} 亿元 (单笔>100万)")
        print(f"   大单:   {capital['large_order']['total_amount_yi']:>8.2f} 亿元 (20-100万)")
        print(f"   中单:   {capital['medium_order']['total_amount_yi']:>8.2f} 亿元 (5-20万)")
        print(f"   小单:   {capital['small_order']['total_amount_yi']:>8.2f} 亿元 (<5万)")

        # 股价表现
        if price['total_pct_change'] is not None:
            print(f"\n📈 股价表现:")
            print(f"   区间涨跌幅: {price['total_pct_change']:>6.2f}%")
            print(f"   日均涨跌幅: {price['avg_pct_change']:>6.2f}%")
            print(f"   上涨天数: {price['positive_pct_days']} 天")
            print(f"   下跌天数: {price['negative_pct_days']} 天")

        # 资金流向判断
        print(f"\n💡 判断建议:")
        if summary['total_net_amount'] > 0 and capital['super_large_order']['total_amount'] > 0:
            if summary['positive_days'] > summary['negative_days']:
                print("   ✅ 主力资金持续流入，趋势向好，可关注")
            else:
                print("   ⚠️ 主力虽有流入但流出天数较多，谨慎观察")
        elif summary['total_net_amount'] < 0:
            if capital['super_large_order']['total_amount'] < 0:
                print("   ❌ 主力资金持续流出，建议规避")
            else:
                print("   ⚠️ 整体净流出但超大单有支撑，关注企稳信号")
        else:
            print("   ➡️ 资金面平衡，等待方向选择")

def get_stock_moneyflow_analysis(ts_code, save_json=True, print_report=True):
    """
    一站式获取指定股票的资金流向分析
    :param ts_code: 股票代码（如 '000001.SZ' 或 '601318.SH'）
    :param save_json: 是否保存JSON文件
    :param print_report: 是否打印报告
    :return: 分析结果字典
    """
    print(f"\n{'='*60}")
    print(f"开始分析股票: {ts_code}")
    print(f"{'='*60}")

    # 1. 获取股票基本信息
    stock_info = get_stock_info(ts_code)
    if not stock_info:
        print(f"❌ 未找到股票: {ts_code}")
        return None

    print(f"股票名称: {stock_info['name']}")
    print(f"所属行业: {stock_info['industry']}")

    # 2. 获取资金流向数据（优先使用moneyflow_dc）
    df = get_stock_moneyflow(ts_code, days=20)  # 多取几天确保有足够数据

    # 如果主接口失败，使用备选接口
    if df.empty:
        print("\n⚠️ 主接口获取失败，尝试备选接口...")
        df = get_stock_moneyflow_alternative(ts_code, days=20)

    if df.empty:
        print("❌ 所有接口均无法获取数据")
        return None

    # 3. 分析各周期
    analyses = {}
    for period in [1, 3, 5, 7, 10, 15]:
        result = analyze_period_moneyflow(df, period)
        if result:
            analyses[period] = result

    # 4. 汇总结果
    final_result = {
        "stock_info": stock_info,
        "analysis_time": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        "data_source": "moneyflow_dc" if 'net_amount_rate' in df.columns else "moneyflow",
        "analyses": analyses
    }

    # 5. 保存和打印
    if save_json:
        save_analysis_to_json(final_result)

    if print_report:
        print_analysis_report(stock_info, analyses)

    return final_result

# ==================== 多股票批量分析功能 ====================
def batch_analyze_stocks(ts_codes, save_json=True):
    """
    批量分析多只股票
    :param ts_codes: 股票代码列表
    :param save_json: 是否保存JSON文件
    :return: 分析结果列表
    """
    results = []
    for ts_code in ts_codes:
        result = get_stock_moneyflow_analysis(ts_code, save_json=save_json, print_report=True)
        if result:
            results.append(result)
        print("\n" + "-"*60)

    # 批量对比分析
    if len(results) > 1:
        print("\n" + "="*90)
        print("【多股票资金流向对比分析】")
        print("="*90)
        print(f"{'股票名称':<10} {'15日净流入(亿)':<15} {'7日净流入(亿)':<14} {'3日净流入(亿)':<14} {'趋势':<10}")
        print("-"*70)

        for result in results:
            name = result['stock_info']['name']
            analysis_15d = result['analyses'].get(15, {})
            analysis_7d = result['analyses'].get(7, {})
            analysis_3d = result['analyses'].get(3, {})

            net_15d = analysis_15d.get('moneyflow_summary', {}).get('total_net_amount_yi', 0)
            net_7d = analysis_7d.get('moneyflow_summary', {}).get('total_net_amount_yi', 0)
            net_3d = analysis_3d.get('moneyflow_summary', {}).get('total_net_amount_yi', 0)

            # 趋势判断
            if net_3d > net_7d > net_15d and net_3d > 0:
                trend = "加速流入"
            elif net_3d < net_7d < net_15d and net_15d < 0:
                trend = "流出减缓"
            elif net_3d > 0 and net_15d > 0:
                trend = "持续流入"
            elif net_3d < 0 and net_15d < 0:
                trend = "持续流出"
            else:
                trend = "方向不明"

            print(f"{name:<10} {net_15d:>12.2f}      {net_7d:>12.2f}      {net_3d:>12.2f}      {trend:<10}")

    return results

# ==================== 主程序示例 ====================
if __name__ == "__main__":
    # 示例1：分析单只股票
    print("="*60)
    print("示例1：分析单只股票资金流向")
    print("="*60)

    # 分析中国平安
    result = get_stock_moneyflow_analysis('601318.SH', save_json=True, print_report=True)

    # 示例2：批量分析多只股票（取消注释使用）
    # print("\n" + "="*60)
    # print("示例2：批量分析多只股票")
    # print("="*60)
    #
    # stock_list = [
    #     '000001.SZ',   # 平安银行
    #     '002415.SZ',   # 海康威视
    #     '600519.SH',   # 贵州茅台
    # ]
    # batch_analyze_stocks(stock_list, save_json=True)

    # 示例3：自定义股票代码分析
    # custom_code = input("\n请输入股票代码（如 000001.SZ）: ")
    # if custom_code:
    #     get_stock_moneyflow_analysis(custom_code)
