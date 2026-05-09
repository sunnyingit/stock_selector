import tushare as ts
import pandas as pd
import json
import numpy as np
import os
from datetime import datetime, timedelta

# 初始化接口（请替换为你的 token）
ts.set_token('474912a1549b5d7e04acd729ba06cb5880a9e3624e1eaea0f301ecee')
pro = ts.pro_api()

def ensure_directory(directory):
    """确保目录存在，如果不存在则创建"""
    if not os.path.exists(directory):
        os.makedirs(directory)
        print(f"✓ 创建目录: {directory}")

def analyze_moneyflow_trends(df, flow_type="industry"):
    """
    分析资金流向趋势，返回流入流出前十
    :param df: 资金流向数据DataFrame
    :param flow_type: 数据类型（industry/concept）
    :return: 分析结果字典
    """
    if df is None or df.empty:
        return None

    analysis = {
        "type": flow_type,
        "analysis_time": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        "top_inflow": [],
        "top_outflow": [],
        "statistics": {}
    }

    # 检查是否有 net_amount 字段
    if 'net_amount' not in df.columns:
        if 'net_buy_amount' in df.columns:
            sort_field = 'net_buy_amount'
            analysis['sort_by'] = 'net_buy_amount'
        elif 'net_inflow' in df.columns:
            sort_field = 'net_inflow'
            analysis['sort_by'] = 'net_inflow'
        else:
            analysis['sort_by'] = None
            return analysis
    else:
        sort_field = 'net_amount'
        analysis['sort_by'] = 'net_amount'

    # 确定名称字段
    if 'industry' in df.columns:
        name_field = 'industry'
    elif 'name' in df.columns:
        name_field = 'name'
    elif 'concept' in df.columns:
        name_field = 'concept'
    else:
        name_field = df.columns[0]

    # 资金净流入前十（正值最大）
    inflow_data = df[df[sort_field] > 0].nlargest(10, sort_field)
    for _, row in inflow_data.iterrows():
        item = {
            "name": row[name_field],
            "net_amount": float(row[sort_field]),
            "net_amount_yi": round(float(row[sort_field]) / 1e8, 2),
            "pct_change": float(row.get('pct_change', 0)) if pd.notna(row.get('pct_change')) else None,
            "lead_stock": row.get('lead_stock', '') if pd.notna(row.get('lead_stock')) else ''
        }
        analysis['top_inflow'].append(item)

    # 资金净流出前十（负值最小，即流出最多）
    outflow_data = df[df[sort_field] < 0].nsmallest(10, sort_field)
    for _, row in outflow_data.iterrows():
        item = {
            "name": row[name_field],
            "net_amount": float(row[sort_field]),
            "net_amount_yi": round(float(row[sort_field]) / 1e8, 2),
            "pct_change": float(row.get('pct_change', 0)) if pd.notna(row.get('pct_change')) else None,
            "lead_stock": row.get('lead_stock', '') if pd.notna(row.get('lead_stock')) else ''
        }
        analysis['top_outflow'].append(item)

    # 统计信息
    analysis['statistics'] = {
        "total_inflow_sectors": len(df[df[sort_field] > 0]),
        "total_outflow_sectors": len(df[df[sort_field] < 0]),
        "total_neutral_sectors": len(df[df[sort_field] == 0]),
        "total_net_amount": float(df[sort_field].sum()),
        "total_net_amount_yi": round(float(df[sort_field].sum()) / 1e8, 2),
        "avg_inflow": round(df[df[sort_field] > 0][sort_field].mean() / 1e8, 2) if len(df[df[sort_field] > 0]) > 0 else 0,
        "avg_outflow": round(df[df[sort_field] < 0][sort_field].mean() / 1e8, 2) if len(df[df[sort_field] < 0]) > 0 else 0
    }

    return analysis

def get_all_money_flows(trade_date=None):
    """
    获取四类资金流向数据
    :param trade_date: 交易日期，格式 YYYYMMDD，默认为最新交易日
    :return: 包含四类数据的字典
    """
    # 获取默认交易日期
    if trade_date is None:
        cal = pro.trade_cal(exchange='SSE', is_open='1')
        trade_date = cal[cal['cal_date'] <= datetime.now().strftime('%Y%m%d')]['cal_date'].max()

    print(f"获取日期: {trade_date}")
    result = {
        "data_date": trade_date,
        "fetch_time": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        "concept_moneyflow": None,
        "industry_moneyflow": None,
        "market_moneyflow": None,
        "north_moneyflow": None,
        "analysis": {}
    }

    # 1. 同花顺概念板块资金流向
    print("\n1. 正在获取同花顺概念板块资金流向...")
    try:
        df_concept = pro.moneyflow_cnt_ths(trade_date=trade_date)
        if df_concept is not None and not df_concept.empty:
            result['concept_moneyflow'] = {
                "count": len(df_concept),
                "data": df_concept.to_dict(orient='records')
            }
            result['analysis']['concept'] = analyze_moneyflow_trends(df_concept, "concept")
            print(f"   ✓ 获取到 {len(df_concept)} 个概念板块数据")
            if result['analysis']['concept'] and result['analysis']['concept']['top_inflow']:
                print(f"     概念流入第一: {result['analysis']['concept']['top_inflow'][0]['name']} ({result['analysis']['concept']['top_inflow'][0]['net_amount_yi']}亿元)")
        else:
            result['concept_moneyflow'] = {"count": 0, "data": []}
            print("   未获取到数据")
    except Exception as e:
        print(f"   ❌ 获取失败: {e}")
        result['concept_moneyflow'] = {"error": str(e), "count": 0, "data": []}

    # 2. 同花顺行业资金流向
    print("\n2. 正在获取同花顺行业资金流向...")
    try:
        df_industry = pro.moneyflow_ind_ths(trade_date=trade_date)
        if df_industry is not None and not df_industry.empty:
            net_amount_sum = df_industry['net_amount'].sum() if 'net_amount' in df_industry.columns else 0
            inflow_count = len(df_industry[df_industry['net_amount'] > 0]) if 'net_amount' in df_industry.columns else 0
            outflow_count = len(df_industry[df_industry['net_amount'] < 0]) if 'net_amount' in df_industry.columns else 0

            result['industry_moneyflow'] = {
                "count": len(df_industry),
                "summary": {
                    "total_net_amount": float(net_amount_sum),
                    "total_net_amount_yi": round(float(net_amount_sum) / 1e8, 2),
                    "inflow_sectors": inflow_count,
                    "outflow_sectors": outflow_count,
                },
                "data": df_industry.to_dict(orient='records')
            }

            result['analysis']['industry'] = analyze_moneyflow_trends(df_industry, "industry")
            print(f"   ✓ 获取到 {len(df_industry)} 个行业板块数据")
            if 'net_amount' in df_industry.columns:
                print(f"     净流入板块: {inflow_count}个，净流出板块: {outflow_count}个")
            if result['analysis']['industry'] and result['analysis']['industry']['top_inflow']:
                print(f"     行业流入第一: {result['analysis']['industry']['top_inflow'][0]['name']} ({result['analysis']['industry']['top_inflow'][0]['net_amount_yi']}亿元)")
        else:
            result['industry_moneyflow'] = {"count": 0, "data": [], "summary": {}}
            print("   未获取到数据")
    except Exception as e:
        print(f"   ❌ 获取失败: {e}")
        result['industry_moneyflow'] = {"error": str(e), "count": 0, "data": [], "summary": {}}

    # 3. 大盘资金流向
    print("\n3. 正在获取大盘资金流向...")
    try:
        main_indices = [
            {'code': '000001.SH', 'name': '上证指数'},
            {'code': '399001.SZ', 'name': '深证成指'},
            {'code': '000300.SH', 'name': '沪深300'},
            {'code': '399006.SZ', 'name': '创业板指'},
        ]

        indices_str = ','.join([idx['code'] for idx in main_indices])
        df_market = pro.index_dailybasic(
            trade_date=trade_date,
            ts_code=indices_str,
            fields='ts_code,trade_date,pe,pe_ttm,pb,turnover_rate'
        )

        df_turnover = pro.index_daily(
            trade_date=trade_date,
            ts_code='000001.SH',
            fields='ts_code,trade_date,vol,amount'
        )

        market_data = []
        for idx in main_indices:
            idx_data = df_market[df_market['ts_code'] == idx['code']] if not df_market.empty else pd.DataFrame()
            market_item = {
                "name": idx['name'],
                "code": idx['code'],
                "pe": float(idx_data['pe'].iloc[0]) if not idx_data.empty and pd.notna(idx_data['pe'].iloc[0]) else None,
                "turnover_rate": float(idx_data['turnover_rate'].iloc[0]) if not idx_data.empty and pd.notna(idx_data['turnover_rate'].iloc[0]) else None,
            }
            market_data.append(market_item)

        total_amount = float(df_turnover['amount'].iloc[0]) if not df_turnover.empty else None

        result['market_moneyflow'] = {
            "trade_date": trade_date,
            "total_turnover": total_amount,
            "total_turnover_yi": round(total_amount / 1e8, 2) if total_amount else None,
            "indices": market_data
        }
        print(f"   ✓ 上证指数成交额: {result['market_moneyflow']['total_turnover_yi']} 亿元")

    except Exception as e:
        print(f"   ❌ 获取失败: {e}")
        result['market_moneyflow'] = {"error": str(e)}

    # 4. 沪深港通资金流向
    print("\n4. 正在获取沪深港通资金流向...")
    try:
        df_sh = pro.hk_hold(trade_date=trade_date, exchange='SH')
        df_sz = pro.hk_hold(trade_date=trade_date, exchange='SZ')

        north_data = {
            "trade_date": trade_date,
            "shanghai": {
                "count": len(df_sh) if df_sh is not None else 0,
                "data": df_sh.to_dict(orient='records') if df_sh is not None and not df_sh.empty else []
            },
            "shenzhen": {
                "count": len(df_sz) if df_sz is not None else 0,
                "data": df_sz.to_dict(orient='records') if df_sz is not None and not df_sz.empty else []
            },
            "summary": {
                "total_hold_count": (len(df_sh) if df_sh is not None else 0) + (len(df_sz) if df_sz is not None else 0)
            }
        }

        result['north_moneyflow'] = north_data
        print(f"   ✓ 沪股通持股: {north_data['shanghai']['count']} 只")
        print(f"   ✓ 深股通持股: {north_data['shenzhen']['count']} 只")

    except Exception as e:
        print(f"   ❌ 获取失败: {e}")
        result['north_moneyflow'] = {"error": str(e)}

    return result

def analyze_historical_data(days=3):
    """
    分析历史资金流向数据（从已保存的JSON文件读取）
    :param days: 分析天数（3或7）
    :return: 分析结果字典
    """
    print(f"\n{'='*80}")
    print(f"开始分析最近{days}天资金流向趋势")
    print(f"{'='*80}")

    money_flow_dir = "money_flow"
    if not os.path.exists(money_flow_dir):
        print(f"❌ 目录 {money_flow_dir} 不存在，请先获取当天数据")
        return None

    # 获取所有资金流向文件
    files = [f for f in os.listdir(money_flow_dir) if f.startswith("money_flow_") and f.endswith(".json")]
    files.sort(reverse=True)  # 最新的在前

    if len(files) < days:
        print(f"⚠️ 只有 {len(files)} 天的数据，不足 {days} 天，将使用全部数据")
        days = len(files)

    selected_files = files[:days]
    selected_files.sort()  # 按时间正序排列

    print(f"分析日期范围: {selected_files[0][11:19]} 至 {selected_files[-1][11:19]}")

    # 存储累计数据
    cumulative_industry = {}
    cumulative_concept = {}

    for file in selected_files:
        file_path = os.path.join(money_flow_dir, file)
        with open(file_path, 'r', encoding='utf-8') as f:
            data = json.load(f)

        trade_date = data.get('data_date', 'unknown')

        # 处理行业数据
        industry_data = data.get('industry_moneyflow', {})
        if industry_data and 'data' in industry_data:
            for item in industry_data['data']:
                industry_name = item.get('industry', '')
                net_amount = item.get('net_amount', 0)

                if industry_name not in cumulative_industry:
                    cumulative_industry[industry_name] = {
                        "name": industry_name,
                        "total_net_amount": 0,
                        "positive_days": 0,
                        "negative_days": 0,
                        "daily_records": []
                    }

                cumulative_industry[industry_name]["total_net_amount"] += net_amount
                cumulative_industry[industry_name]["daily_records"].append({
                    "date": trade_date,
                    "net_amount_yi": round(net_amount / 1e8, 2)
                })

                if net_amount > 0:
                    cumulative_industry[industry_name]["positive_days"] += 1
                elif net_amount < 0:
                    cumulative_industry[industry_name]["negative_days"] += 1

        # 处理概念数据
        concept_data = data.get('concept_moneyflow', {})
        if concept_data and 'data' in concept_data:
            for item in concept_data['data']:
                concept_name = item.get('name', item.get('concept', ''))
                net_amount = item.get('net_amount', 0)

                if concept_name not in cumulative_concept:
                    cumulative_concept[concept_name] = {
                        "name": concept_name,
                        "total_net_amount": 0,
                        "positive_days": 0,
                        "negative_days": 0,
                        "daily_records": []
                    }

                cumulative_concept[concept_name]["total_net_amount"] += net_amount
                cumulative_concept[concept_name]["daily_records"].append({
                    "date": trade_date,
                    "net_amount_yi": round(net_amount / 1e8, 2)
                })

                if net_amount > 0:
                    cumulative_concept[concept_name]["positive_days"] += 1
                elif net_amount < 0:
                    cumulative_concept[concept_name]["negative_days"] += 1

    # 生成分析结果
    analysis_result = {
        "analysis_type": f"{days}_days_cumulative",
        "analysis_date": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        "date_range": {
            "start": selected_files[0][11:19],
            "end": selected_files[-1][11:19],
            "days_count": days
        },
        "industry_analysis": {},
        "concept_analysis": {}
    }

    # 分析行业数据
    if cumulative_industry:
        industry_list = list(cumulative_industry.values())
        industry_list.sort(key=lambda x: x["total_net_amount"], reverse=True)

        # 累计流入Top10
        inflow_top10 = []
        for item in industry_list[:10]:
            inflow_top10.append({
                "name": item["name"],
                "total_net_amount_yi": round(item["total_net_amount"] / 1e8, 2),
                "positive_days": item["positive_days"],
                "negative_days": item["negative_days"],
                "avg_daily_yi": round(item["total_net_amount"] / days / 1e8, 2),
                "trend": "持续流入" if item["positive_days"] > item["negative_days"] else "震荡"
            })

        # 累计流出Top10
        outflow_top10 = []
        outflow_items = [item for item in industry_list if item["total_net_amount"] < 0]
        outflow_items.sort(key=lambda x: x["total_net_amount"])
        for item in outflow_items[:10]:
            outflow_top10.append({
                "name": item["name"],
                "total_net_amount_yi": round(abs(item["total_net_amount"]) / 1e8, 2),
                "positive_days": item["positive_days"],
                "negative_days": item["negative_days"],
                "avg_daily_yi": round(abs(item["total_net_amount"]) / days / 1e8, 2),
                "trend": "持续流出" if item["negative_days"] > item["positive_days"] else "震荡"
            })

        # 统计信息
        total_inflow = sum([item["total_net_amount"] for item in industry_list if item["total_net_amount"] > 0])
        total_outflow = sum([abs(item["total_net_amount"]) for item in industry_list if item["total_net_amount"] < 0])

        analysis_result["industry_analysis"] = {
            "total_sectors": len(industry_list),
            "total_inflow_yi": round(total_inflow / 1e8, 2),
            "total_outflow_yi": round(total_outflow / 1e8, 2),
            "net_money_yi": round((total_inflow - total_outflow) / 1e8, 2),
            "top10_inflow": inflow_top10,
            "top10_outflow": outflow_top10
        }

    # 分析概念数据
    if cumulative_concept:
        concept_list = list(cumulative_concept.values())
        concept_list.sort(key=lambda x: x["total_net_amount"], reverse=True)

        # 累计流入Top10
        inflow_top10 = []
        for item in concept_list[:10]:
            inflow_top10.append({
                "name": item["name"],
                "total_net_amount_yi": round(item["total_net_amount"] / 1e8, 2),
                "positive_days": item["positive_days"],
                "negative_days": item["negative_days"],
                "avg_daily_yi": round(item["total_net_amount"] / days / 1e8, 2),
                "trend": "持续流入" if item["positive_days"] > item["negative_days"] else "震荡"
            })

        # 累计流出Top10
        outflow_top10 = []
        outflow_items = [item for item in concept_list if item["total_net_amount"] < 0]
        outflow_items.sort(key=lambda x: x["total_net_amount"])
        for item in outflow_items[:10]:
            outflow_top10.append({
                "name": item["name"],
                "total_net_amount_yi": round(abs(item["total_net_amount"]) / 1e8, 2),
                "positive_days": item["positive_days"],
                "negative_days": item["negative_days"],
                "avg_daily_yi": round(abs(item["total_net_amount"]) / days / 1e8, 2),
                "trend": "持续流出" if item["negative_days"] > item["positive_days"] else "震荡"
            })

        # 统计信息
        total_inflow = sum([item["total_net_amount"] for item in concept_list if item["total_net_amount"] > 0])
        total_outflow = sum([abs(item["total_net_amount"]) for item in concept_list if item["total_net_amount"] < 0])

        analysis_result["concept_analysis"] = {
            "total_sectors": len(concept_list),
            "total_inflow_yi": round(total_inflow / 1e8, 2),
            "total_outflow_yi": round(total_outflow / 1e8, 2),
            "net_money_yi": round((total_inflow - total_outflow) / 1e8, 2),
            "top10_inflow": inflow_top10,
            "top10_outflow": outflow_top10
        }

    return analysis_result

def save_to_json(data, directory="market_money_flow", filename=None):
    """保存数据为 JSON 文件到指定目录"""
    ensure_directory(directory)

    if filename is None:
        filename = f"money_flow_{data.get('data_date', datetime.now().strftime('%Y%m%d'))}.json"

    filepath = os.path.join(directory, filename)

    def convert_to_serializable(obj):
        if isinstance(obj, (pd.Timestamp, datetime)):
            return obj.strftime('%Y-%m-%d %H:%M:%S')
        if isinstance(obj, (np.integer, np.floating)):
            return float(obj)
        if pd.isna(obj):
            return None
        return obj

    def deep_convert(obj):
        if isinstance(obj, dict):
            return {k: deep_convert(v) for k, v in obj.items()}
        elif isinstance(obj, list):
            return [deep_convert(item) for item in obj]
        else:
            return convert_to_serializable(obj)

    serializable_data = deep_convert(data)

    with open(filepath, 'w', encoding='utf-8') as f:
        json.dump(serializable_data, f, ensure_ascii=False, indent=2)

    print(f"\n✓ 数据已保存至: {filepath}")
    return filepath

def print_daily_analysis(data):
    """打印当天分析报告"""
    print("\n" + "="*80)
    print("【当天资金流向分析报告】")
    print("="*80)

    # 行业资金流向分析
    if 'industry' in data.get('analysis', {}):
        industry_analysis = data['analysis']['industry']
        if industry_analysis and industry_analysis.get('top_inflow'):
            print(f"\n【行业板块 - 当日资金净流入 TOP 10】")
            print("-" * 70)
            for i, item in enumerate(industry_analysis['top_inflow'], 1):
                print(f"{i:2}. {item['name']:12} | +{item['net_amount_yi']:8.2f}亿元 | 涨跌: {item.get('pct_change', 'N/A'):>6}%")

            print(f"\n【行业板块 - 当日资金净流出 TOP 10】")
            print("-" * 70)
            for i, item in enumerate(industry_analysis['top_outflow'], 1):
                print(f"{i:2}. {item['name']:12} | {item['net_amount_yi']:8.2f}亿元 | 涨跌: {item.get('pct_change', 'N/A'):>6}%")

    # 大盘信息
    if data.get('market_moneyflow') and data['market_moneyflow'].get('total_turnover_yi'):
        print(f"\n【大盘概况】")
        print(f"  成交额: {data['market_moneyflow']['total_turnover_yi']} 亿元")

def print_historical_analysis(analysis, days):
    """打印历史分析报告"""
    if not analysis:
        return

    print("\n" + "="*80)
    print(f"【最近{days}天资金流向累计分析报告】")
    print("="*80)
    print(f"分析周期: {analysis['date_range']['start']} 至 {analysis['date_range']['end']} (共{days}天)")

    # 行业分析
    if analysis.get('industry_analysis'):
        industry = analysis['industry_analysis']
        print(f"\n【行业板块 - {days}天累计净流入 TOP 10】")
        print("-" * 80)
        print(f"{'排名':<4} {'行业名称':<12} {'累计流入(亿)':<12} {'流入天数':<8} {'流出天数':<8} {'日均(亿)':<10} {'趋势':<10}")
        print("-" * 80)
        for i, item in enumerate(industry['top10_inflow'], 1):
            print(f"{i:<4} {item['name']:<12} {item['total_net_amount_yi']:>10.2f}    {item['positive_days']:<6}天    {item['negative_days']:<6}天    {item['avg_daily_yi']:>8.2f}    {item['trend']:<10}")

        print(f"\n【行业板块 - {days}天累计净流出 TOP 10】")
        print("-" * 80)
        print(f"{'排名':<4} {'行业名称':<12} {'累计流出(亿)':<12} {'流入天数':<8} {'流出天数':<8} {'日均(亿)':<10} {'趋势':<10}")
        print("-" * 80)
        for i, item in enumerate(industry['top10_outflow'], 1):
            print(f"{i:<4} {item['name']:<12} {item['total_net_amount_yi']:>10.2f}    {item['positive_days']:<6}天    {item['negative_days']:<6}天    {item['avg_daily_yi']:>8.2f}    {item['trend']:<10}")

        print(f"\n【行业统计】")
        print(f"  总板块数: {industry['total_sectors']}")
        print(f"  总流入资金: {industry['total_inflow_yi']} 亿元")
        print(f"  总流出资金: {industry['total_outflow_yi']} 亿元")
        print(f"  净流入资金: {industry['net_money_yi']} 亿元")

    # 概念分析
    if analysis.get('concept_analysis'):
        concept = analysis['concept_analysis']
        print(f"\n【概念板块 - {days}天累计净流入 TOP 10】")
        print("-" * 80)
        print(f"{'排名':<4} {'概念名称':<15} {'累计流入(亿)':<12} {'流入天数':<8} {'流出天数':<8} {'日均(亿)':<10} {'趋势':<10}")
        print("-" * 80)
        for i, item in enumerate(concept['top10_inflow'], 1):
            print(f"{i:<4} {item['name']:<15} {item['total_net_amount_yi']:>10.2f}    {item['positive_days']:<6}天    {item['negative_days']:<6}天    {item['avg_daily_yi']:>8.2f}    {item['trend']:<10}")

        print(f"\n【概念板块 - {days}天累计净流出 TOP 10】")
        print("-" * 80)
        print(f"{'排名':<4} {'概念名称':<15} {'累计流出(亿)':<12} {'流入天数':<8} {'流出天数':<8} {'日均(亿)':<10} {'趋势':<10}")
        print("-" * 80)
        for i, item in enumerate(concept['top10_outflow'], 1):
            print(f"{i:<4} {item['name']:<15} {item['total_net_amount_yi']:>10.2f}    {item['positive_days']:<6}天    {item['negative_days']:<6}天    {item['avg_daily_yi']:>8.2f}    {item['trend']:<10}")

# ==================== 主程序 ====================
if __name__ == "__main__":
    try:
        # 创建 money_flow 目录
        ensure_directory("money_flow")

        # 第一步：获取当天数据
        print("="*80)
        print("第一步：获取当天资金流向数据")
        print("="*80)
        money_flow_data = get_all_money_flows()

        # 保存当天数据
        json_file = save_to_json(money_flow_data, directory="money_flow")

        # 打印当天分析
        print_daily_analysis(money_flow_data)

        # 第二步：分析历史数据（3天和7天）
        # 分析最近3天
        analysis_3d = analyze_historical_data(days=3)
        if analysis_3d:
            print_historical_analysis(analysis_3d, 3)
            # 保存3天分析结果
            save_to_json(analysis_3d, directory="money_flow", filename=f"analysis_3days_{datetime.now().strftime('%Y%m%d')}.json")

        # 分析最近7天
        analysis_7d = analyze_historical_data(days=7)
        if analysis_7d:
            print_historical_analysis(analysis_7d, 7)
            # 保存7天分析结果
            save_to_json(analysis_7d, directory="money_flow", filename=f"analysis_7days_{datetime.now().strftime('%Y%m%d')}.json")

        # 最终统计
        print("\n" + "="*80)
        print("【数据统计摘要】")
        print("="*80)
        if money_flow_data.get('industry_moneyflow') and money_flow_data['industry_moneyflow'].get('count'):
            print(f"当天行业板块数量: {money_flow_data['industry_moneyflow']['count']}")
        if money_flow_data.get('concept_moneyflow') and money_flow_data['concept_moneyflow'].get('count'):
            print(f"当天概念板块数量: {money_flow_data['concept_moneyflow']['count']}")
        if money_flow_data.get('market_moneyflow') and money_flow_data['market_moneyflow'].get('total_turnover_yi'):
            print(f"当天大盘成交额: {money_flow_data['market_moneyflow']['total_turnover_yi']} 亿元")

        print(f"\n✅ 所有数据获取和分析完成！")
        print(f"📁 数据保存在 money_flow/ 目录下:")
        print(f"   - 当天数据: {os.path.basename(json_file)}")
        print(f"   - 3天分析: analysis_3days_{datetime.now().strftime('%Y%m%d')}.json")
        print(f"   - 7天分析: analysis_7days_{datetime.now().strftime('%Y%m%d')}.json")

    except Exception as e:
        print(f"\n❌ 程序运行出错: {e}")
        import traceback
        traceback.print_exc()
