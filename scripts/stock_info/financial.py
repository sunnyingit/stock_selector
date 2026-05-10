import tushare as ts
import pandas as pd
import json
import os
from datetime import datetime, timedelta
import hashlib

# 初始化接口（请替换为你的 token）
ts.set_token('474912a1549b5d7e04acd729ba06cb5880a9e3624e1eaea0f301ecee')
pro = ts.pro_api()

def ensure_directory(directory):
    """确保目录存在"""
    if not os.path.exists(directory):
        os.makedirs(directory)
        print(f"✓ 创建目录: {directory}")

def get_cache_file_path(ts_code, data_type, cache_dir="cache_financial"):
    """
    生成缓存文件路径
    :param ts_code: 股票代码
    :param data_type: 数据类型（financial/stock_info等）
    :param cache_dir: 缓存目录
    :return: 文件路径
    """
    if not os.path.exists(cache_dir):
        os.makedirs(cache_dir)

    # 使用股票代码和数据类型生成文件名
    safe_code = ts_code.replace('.', '_')
    filename = f"{safe_code}_{data_type}.json"
    return os.path.join(cache_dir, filename)

def is_cache_valid(file_path, max_age_days=7):
    """
    检查缓存文件是否有效
    :param file_path: 缓存文件路径
    :param max_age_days: 最大有效期天数
    :return: 是否有效
    """
    if not os.path.exists(file_path):
        return False

    # 获取文件修改时间
    file_mtime = datetime.fromtimestamp(os.path.getmtime(file_path))
    # 检查是否在有效期内
    if datetime.now() - file_mtime <= timedelta(days=max_age_days):
        return True
    return False

def load_from_cache(file_path):
    """
    从缓存文件加载数据
    :param file_path: 缓存文件路径
    :return: 缓存的数据
    """
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            data = json.load(f)
        print(f"   ✓ 从缓存加载数据 (文件: {os.path.basename(file_path)})")
        return data
    except Exception as e:
        print(f"   ⚠️ 缓存文件读取失败: {e}")
        return None

def save_to_cache(data, file_path):
    """
    保存数据到缓存文件
    :param data: 要保存的数据
    :param file_path: 缓存文件路径
    """
    try:
        # 添加缓存元数据
        cache_data = {
            "cache_info": {
                "created_at": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
                "expires_at": (datetime.now() + timedelta(days=7)).strftime('%Y-%m-%d %H:%M:%S'),
                "data_version": "1.0"
            },
            "data": data
        }

        with open(file_path, 'w', encoding='utf-8') as f:
            json.dump(cache_data, f, ensure_ascii=False, indent=2, default=str)
        print(f"   ✓ 数据已缓存到: {file_path}")
        return True
    except Exception as e:
        print(f"   ⚠️ 缓存保存失败: {e}")
        return False

def get_stock_basic_info(ts_code, use_cache=True, cache_days=7):
    """
    获取股票基本信息（带缓存）
    :param ts_code: 股票代码
    :param use_cache: 是否使用缓存
    :param cache_days: 缓存有效期天数
    :return: 股票信息字典
    """
    cache_file = get_cache_file_path(ts_code, "basic_info", "cache_financial")

    # 尝试从缓存加载
    if use_cache and is_cache_valid(cache_file, cache_days):
        cached_data = load_from_cache(cache_file)
        if cached_data and cached_data.get('data'):
            return cached_data['data']

    # 从API获取
    try:
        df = pro.stock_basic(ts_code=ts_code, fields='ts_code,symbol,name,industry,market,exchange,list_date')
        if df is not None and not df.empty:
            stock_info = {
                'ts_code': df.iloc[0]['ts_code'],
                'symbol': df.iloc[0]['symbol'],
                'name': df.iloc[0]['name'],
                'industry': df.iloc[0]['industry'] if pd.notna(df.iloc[0]['industry']) else "未知",
                'market': df.iloc[0]['market'] if pd.notna(df.iloc[0]['market']) else "未知",
                'exchange': df.iloc[0]['exchange'],
                'list_date': df.iloc[0]['list_date'] if pd.notna(df.iloc[0]['list_date']) else "未知"
            }
            # 保存到缓存
            if use_cache:
                save_to_cache(stock_info, cache_file)
            return stock_info
    except Exception as e:
        print(f"获取股票信息失败: {e}")
    return None

def get_financial_disclosure_info(ts_code, report_periods=None, use_cache=True, cache_days=7):
    """
    获取指定股票的财务披露时间信息（带缓存）
    :param ts_code: 股票代码
    :param report_periods: 报告期列表
    :param use_cache: 是否使用缓存
    :param cache_days: 缓存有效期天数
    :return: 披露时间信息列表
    """
    cache_file = get_cache_file_path(ts_code, "disclosure_info", "cache_financial")

    # 尝试从缓存加载
    if use_cache and is_cache_valid(cache_file, cache_days):
        cached_data = load_from_cache(cache_file)
        if cached_data and cached_data.get('data'):
            print(f"   ✓ 使用缓存的披露信息")
            return cached_data['data']

    if report_periods is None:
        report_periods = []
        current_date = datetime.now()
        for i in range(4):
            year = current_date.year
            month = current_date.month
            if month <= 3:
                quarter_end = f"{year-1}1231"
            elif month <= 6:
                quarter_end = f"{year}0331"
            elif month <= 9:
                quarter_end = f"{year}0630"
            else:
                quarter_end = f"{year}0930"
            report_periods.append(quarter_end)
            current_date = current_date - timedelta(days=90)

    print(f"\n正在获取 {ts_code} 的财务披露时间信息...")

    disclosure_info = []

    for period in report_periods:
        try:
            df_income = pro.income(
                ts_code=ts_code,
                period=period,
                fields='ts_code,ann_date,f_ann_date,end_date,report_type'
            )

            if df_income is not None and not df_income.empty:
                for _, row in df_income.iterrows():
                    end_date = row['end_date']
                    report_desc = get_report_desc(end_date)

                    disclosure_info.append({
                        'ts_code': ts_code,
                        'report_period': end_date,
                        'report_desc': report_desc,
                        'ann_date': row['ann_date'],
                        'f_ann_date': row['f_ann_date'],
                        'report_type': row['report_type'],
                        'source': 'income'
                    })
            else:
                df_disclosure = pro.disclosure(
                    ts_code=ts_code,
                    start_date=period[:4] + '0101',
                    end_date=period[:4] + '1231',
                    fields='ts_code,ann_date,end_date,title'
                )

                if df_disclosure is not None and not df_disclosure.empty:
                    for _, row in df_disclosure.iterrows():
                        title = row['title']
                        if any(keyword in title for keyword in ['年报', '半年报', '季报', '报告', '财务']):
                            disclosure_info.append({
                                'ts_code': ts_code,
                                'report_period': row['end_date'] if pd.notna(row['end_date']) else period,
                                'report_desc': get_report_desc(row['end_date'] if pd.notna(row['end_date']) else period),
                                'ann_date': row['ann_date'],
                                'f_ann_date': row['ann_date'],
                                'title': title,
                                'source': 'disclosure'
                            })

        except Exception as e:
            print(f"  获取 {period} 披露信息失败: {e}")

    if disclosure_info:
        # 去重
        unique_info = []
        seen = set()
        for item in disclosure_info:
            key = f"{item['report_period']}_{item['ann_date']}"
            if key not in seen:
                seen.add(key)
                unique_info.append(item)

        print(f"  ✓ 获取到 {len(unique_info)} 条披露信息")

        # 保存到缓存
        if use_cache:
            save_to_cache(unique_info, cache_file)

        return unique_info
    else:
        print("  ⚠️ 未获取到披露信息")
        return []

def get_financial_statements(ts_code, report_periods=None, use_cache=True, cache_days=7):
    """
    获取指定股票的财务报表数据（带缓存）
    :param ts_code: 股票代码
    :param report_periods: 报告期列表
    :param use_cache: 是否使用缓存
    :param cache_days: 缓存有效期天数
    :return: 财务数据字典
    """
    cache_file = get_cache_file_path(ts_code, "financial_statements", "cache_financial")

    # 尝试从缓存加载
    if use_cache and is_cache_valid(cache_file, cache_days):
        cached_data = load_from_cache(cache_file)
        if cached_data and cached_data.get('data'):
            print(f"   ✓ 使用缓存的财务报表数据")
            return cached_data['data']

    if report_periods is None:
        current_date = datetime.now()
        report_periods = []
        for i in range(4):
            year = current_date.year
            if i == 0:
                period = f"{year-1}1231" if current_date.month <= 4 else f"{year}0331"
            elif i == 1:
                period = f"{year}0630"
            elif i == 2:
                period = f"{year}0930"
            else:
                period = f"{year}1231"
            report_periods.append(period)

    print(f"\n正在获取 {ts_code} 的财务报表数据...")

    financial_data = {
        'income': [],
        'balance': [],
        'cashflow': [],
        'indicator': []
    }

    for period in report_periods:
        # 1. 获取利润表数据
        try:
            df_income = pro.income(
                ts_code=ts_code,
                period=period,
                fields='ts_code,end_date,basic_eps,diluted_eps,total_revenue,operate_profit,n_income,n_income_attr_p,rd_exp'
            )
            if df_income is not None and not df_income.empty:
                for _, row in df_income.iterrows():
                    financial_data['income'].append({
                        'report_period': row['end_date'],
                        'basic_eps': row['basic_eps'] if pd.notna(row['basic_eps']) else None,
                        'diluted_eps': row['diluted_eps'] if pd.notna(row['diluted_eps']) else None,
                        'total_revenue': row['total_revenue'] if pd.notna(row['total_revenue']) else None,
                        'operate_profit': row['operate_profit'] if pd.notna(row['operate_profit']) else None,
                        'net_profit': row['n_income'] if pd.notna(row['n_income']) else None,
                        'net_profit_parent': row['n_income_attr_p'] if pd.notna(row['n_income_attr_p']) else None,
                        'rd_expense': row['rd_exp'] if pd.notna(row['rd_exp']) else None
                    })
        except Exception as e:
            print(f"  获取 {period} 利润表失败: {e}")

        # 2. 获取资产负债表数据
        try:
            df_balance = pro.balancesheet(
                ts_code=ts_code,
                period=period,
                fields='ts_code,end_date,total_assets,total_liab,total_equity,cap_rese,surplus_rese,undistributed_profit'
            )
            if df_balance is not None and not df_balance.empty:
                for _, row in df_balance.iterrows():
                    financial_data['balance'].append({
                        'report_period': row['end_date'],
                        'total_assets': row['total_assets'] if pd.notna(row['total_assets']) else None,
                        'total_liabilities': row['total_liab'] if pd.notna(row['total_liab']) else None,
                        'total_equity': row['total_equity'] if pd.notna(row['total_equity']) else None,
                        'capital_reserve': row['cap_rese'] if pd.notna(row['cap_rese']) else None,
                        'surplus_reserve': row['surplus_rese'] if pd.notna(row['surplus_rese']) else None,
                        'undistributed_profit': row['undistributed_profit'] if pd.notna(row['undistributed_profit']) else None
                    })
        except Exception as e:
            print(f"  获取 {period} 资产负债表失败: {e}")

        # 3. 获取现金流量表数据
        try:
            df_cashflow = pro.cashflow(
                ts_code=ts_code,
                period=period,
                fields='ts_code,end_date,net_profit,operate_flow,c_inf_fr_operate_a,invest_flow,finan_flow'
            )
            if df_cashflow is not None and not df_cashflow.empty:
                for _, row in df_cashflow.iterrows():
                    financial_data['cashflow'].append({
                        'report_period': row['end_date'],
                        'net_profit': row['net_profit'] if pd.notna(row['net_profit']) else None,
                        'operate_cash_flow': row['operate_flow'] if pd.notna(row['operate_flow']) else None,
                        'operate_cash_inflow': row['c_inf_fr_operate_a'] if pd.notna(row['c_inf_fr_operate_a']) else None,
                        'invest_cash_flow': row['invest_flow'] if pd.notna(row['invest_flow']) else None,
                        'financing_cash_flow': row['finan_flow'] if pd.notna(row['finan_flow']) else None
                    })
        except Exception as e:
            print(f"  获取 {period} 现金流量表失败: {e}")

        # 4. 获取常用财务指标
        try:
            df_indicator = pro.fina_indicator(
                ts_code=ts_code,
                period=period,
                fields='ts_code,end_date,roe,roa,gross_profit_margin,net_profit_margin,debt_to_assets,current_ratio,eps_basic'
            )
            if df_indicator is not None and not df_indicator.empty:
                for _, row in df_indicator.iterrows():
                    financial_data['indicator'].append({
                        'report_period': row['end_date'],
                        'roe': row['roe'] if pd.notna(row['roe']) else None,
                        'roa': row['roa'] if pd.notna(row['roa']) else None,
                        'gross_profit_margin': row['gross_profit_margin'] if pd.notna(row['gross_profit_margin']) else None,
                        'net_profit_margin': row['net_profit_margin'] if pd.notna(row['net_profit_margin']) else None,
                        'debt_to_assets': row['debt_to_assets'] if pd.notna(row['debt_to_assets']) else None,
                        'current_ratio': row['current_ratio'] if pd.notna(row['current_ratio']) else None,
                        'eps': row['eps_basic'] if pd.notna(row['eps_basic']) else None
                    })
        except Exception as e:
            print(f"  获取 {period} 财务指标失败: {e}")

    # 保存到缓存
    if use_cache:
        save_to_cache(financial_data, cache_file)

    return financial_data

def get_report_desc(end_date):
    """根据报告期返回描述"""
    if not end_date:
        return "未知"
    end_date_str = str(end_date)
    month_day = end_date_str[4:8]
    if month_day == '1231':
        return f"{end_date_str[:4]}年报"
    elif month_day == '0630':
        return f"{end_date_str[:4]}半年报"
    elif month_day == '0930':
        return f"{end_date_str[:4]}三季报"
    elif month_day == '0331':
        return f"{end_date_str[:4]}一季报"
    else:
        return f"{end_date_str[:4]}财报"

def analyze_financial_data(financial_data, disclosure_info):
    """
    分析财务数据，生成综合报告
    """
    analysis = {
        'disclosure_summary': [],
        'financial_trend': {},
        'key_metrics': {}
    }

    # 披露信息汇总
    if disclosure_info:
        for item in disclosure_info:
            analysis['disclosure_summary'].append({
                'report_period': item.get('report_period'),
                'report_desc': item.get('report_desc'),
                'announcement_date': item.get('ann_date'),
                'days_from_period_end': calculate_days_gap(item.get('report_period'), item.get('ann_date'))
            })

    # 财务数据分析
    income_data = financial_data.get('income', [])
    indicator_data = financial_data.get('indicator', [])

    if income_data:
        income_sorted = sorted(income_data, key=lambda x: x['report_period'])
        # 营业收入趋势
        revenues = [
            {'period': item['report_period'], 'revenue_yi': format_number(item['total_revenue'])}
            for item in income_sorted if item.get('total_revenue')
        ]
        if revenues:
            analysis['financial_trend']['revenue_trend'] = revenues

        # 净利润趋势
        profits = [
            {'period': item['report_period'], 'net_profit_yi': format_number(item['net_profit_parent'])}
            for item in income_sorted if item.get('net_profit_parent')
        ]
        if profits:
            analysis['financial_trend']['net_profit_trend'] = profits

        # 每股收益趋势
        eps_list = [
            {'report_period': item['report_period'], 'basic_eps': item['basic_eps']}
            for item in income_sorted if item.get('basic_eps')
        ]
        if eps_list:
            analysis['financial_trend']['eps_trend'] = eps_list

    # 关键财务指标
    if indicator_data:
        indicator_sorted = sorted(indicator_data, key=lambda x: x['report_period'])
        latest = indicator_sorted[-1] if indicator_sorted else None
        if latest:
            analysis['key_metrics'] = {
                'latest_period': latest.get('report_period'),
                'roe': latest.get('roe'),
                'roa': latest.get('roa'),
                'gross_margin': latest.get('gross_profit_margin'),
                'net_margin': latest.get('net_profit_margin'),
                'debt_ratio': latest.get('debt_to_assets'),
                'current_ratio': latest.get('current_ratio'),
                'eps': latest.get('eps')
            }

    return analysis

def calculate_days_gap(period_end, announce_date):
    """计算报告期结束到公告日期的天数间隔"""
    if not period_end or not announce_date:
        return None
    try:
        period_date = datetime.strptime(str(period_end), '%Y%m%d')
        ann_date = datetime.strptime(str(announce_date), '%Y%m%d')
        return (ann_date - period_date).days
    except:
        return None

def format_number(num):
    """格式化数字，以亿元为单位"""
    if num is None or pd.isna(num):
        return None
    if abs(num) >= 100000000:
        return round(num / 100000000, 2)
    elif abs(num) >= 10000:
        return round(num / 10000, 2)
    return num

def get_complete_financial_report(ts_code, use_cache=True, cache_days=7, save_to_disk=True):
    """
    一站式获取完整的财务披露信息和财务数据（带缓存）
    :param ts_code: 股票代码
    :param use_cache: 是否使用缓存
    :param cache_days: 缓存有效期天数
    :param save_to_disk: 是否保存结果到磁盘
    :return: 完整报告（JSON格式）
    """
    print(f"\n{'='*70}")
    print(f"开始获取 {ts_code} 的财务信息")
    print(f"缓存模式: {'启用' if use_cache else '禁用'}, 有效期: {cache_days}天")
    print(f"{'='*70}")

    # 1. 获取股票基本信息（带缓存）
    stock_info = get_stock_basic_info(ts_code, use_cache=use_cache, cache_days=cache_days)
    if not stock_info:
        print(f"❌ 未找到股票: {ts_code}")
        return None

    print(f"\n股票名称: {stock_info['name']}")
    print(f"所属行业: {stock_info['industry']}")
    print(f"上市日期: {stock_info['list_date']}")

    # 2. 获取财务披露时间信息（带缓存）
    disclosure_info = get_financial_disclosure_info(ts_code, use_cache=use_cache, cache_days=cache_days)

    # 3. 获取财务报表数据（带缓存）
    financial_data = get_financial_statements(ts_code, use_cache=use_cache, cache_days=cache_days)

    # 4. 分析数据
    analysis = analyze_financial_data(financial_data, disclosure_info)

    # 5. 整合结果
    result = {
        'stock_info': stock_info,
        'analysis_time': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        'data_source': 'cache' if (use_cache and is_cache_valid(get_cache_file_path(ts_code, "disclosure_info", "cache_financial"), cache_days)) else 'api',
        'disclosure_info': disclosure_info,
        'financial_statements': financial_data,
        'analysis': analysis
    }

    # 6. 保存到磁盘（如果需要）
    if save_to_disk:
        ensure_directory('stock_financial_analysis')
        filename = f"financial_{ts_code.replace('.', '')}_{datetime.now().strftime('%Y%m%d')}.json"
        filepath = os.path.join('stock_financial_analysis', filename)

        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(result, f, ensure_ascii=False, indent=2, default=str)

        print(f"\n✓ 财务分析报告已保存至: {filepath}")

    # 7. 打印简要报告
    print_financial_summary(stock_info, analysis)

    return result

def print_financial_summary(stock_info, analysis):
    """打印财务摘要"""
    print("\n" + "="*60)
    print(f"【{stock_info['name']}({stock_info['symbol']}) 财务摘要】")
    print("="*60)

    # 财务披露信息
    if analysis['disclosure_summary']:
        print("\n📅 最近披露时间:")
        latest_disclosure = analysis['disclosure_summary'][0] if analysis['disclosure_summary'] else None
        if latest_disclosure:
            print(f"   {latest_disclosure['report_desc']}: {latest_disclosure['announcement_date']}")

    # 最新财务指标
    if analysis['key_metrics']:
        metrics = analysis['key_metrics']
        print(f"\n📊 最新财务指标 ({metrics.get('latest_period', 'N/A')})")
        print(f"   净资产收益率(ROE): {metrics.get('roe', 'N/A')}%")
        print(f"   毛利率: {metrics.get('gross_margin', 'N/A')}%")
        print(f"   净利率: {metrics.get('net_margin', 'N/A')}%")
        print(f"   资产负债率: {metrics.get('debt_ratio', 'N/A')}%")

    # 业绩趋势
    if analysis['financial_trend'].get('revenue_trend'):
        revenues = analysis['financial_trend']['revenue_trend']
        if len(revenues) >= 2:
            latest_revenue = revenues[-1]['revenue_yi']
            prev_revenue = revenues[-2]['revenue_yi']
            if latest_revenue and prev_revenue:
                growth = ((latest_revenue - prev_revenue) / prev_revenue * 100) if prev_revenue != 0 else 0
                print(f"\n💰 营业收入趋势:")
                print(f"   最新: {latest_revenue}亿元, 同比增长: {growth:.1f}%")

# ==================== 缓存管理功能 ====================
def clear_cache(cache_dir="stock_cache_financial", days_old=None):
    """
    清理缓存文件
    :param cache_dir: 缓存目录
    :param days_old: 删除N天前的缓存，None表示删除所有
    """
    if not os.path.exists(cache_dir):
        print(f"缓存目录不存在: {cache_dir}")
        return

    deleted_count = 0
    for filename in os.listdir(cache_dir):
        filepath = os.path.join(cache_dir, filename)
        if os.path.isfile(filepath):
            if days_old is None:
                os.remove(filepath)
                deleted_count += 1
            else:
                file_mtime = datetime.fromtimestamp(os.path.getmtime(filepath))
                if datetime.now() - file_mtime > timedelta(days=days_old):
                    os.remove(filepath)
                    deleted_count += 1

    print(f"✓ 已清理 {deleted_count} 个缓存文件")

def get_cache_info(cache_dir="cache_financial"):
    """获取缓存信息"""
    if not os.path.exists(cache_dir):
        print(f"缓存目录不存在: {cache_dir}")
        return

    print(f"\n缓存目录: {cache_dir}")
    print("-" * 50)

    for filename in os.listdir(cache_dir):
        filepath = os.path.join(cache_dir, filename)
        if os.path.isfile(filepath):
            file_mtime = datetime.fromtimestamp(os.path.getmtime(filepath))
            file_size = os.path.getsize(filepath) / 1024
            age_days = (datetime.now() - file_mtime).days
            print(f"{filename:<40} {file_size:>8.2f}KB   {age_days}天前")

# ==================== 主程序示例 ====================
if __name__ == "__main__":
    # 示例1：使用缓存获取财务信息
    print("="*70)
    print("示例1：获取财务信息（启用缓存，有效期7天）")
    print("="*70)

    # 第一次调用：从API获取
    result1 = get_complete_financial_report('601318.SH', use_cache=True, cache_days=7)

    # 第二次调用（7天内）：从缓存加载
    print("\n" + "="*70)
    print("示例2：再次调用（将从缓存加载）")
    print("="*70)
    result2 = get_complete_financial_report('601318.SH', use_cache=True, cache_days=7)

    print(result2)

    # 查看缓存信息
    print("\n" + "="*70)
    print("示例3：查看缓存信息")
    print("="*70)
    get_cache_info()

    # 示例4：禁用缓存，强制从API获取
    # print("\n" + "="*70)
    # print("示例4：禁用缓存，强制从API获取")
    # print("="*70)
    # result3 = get_complete_financial_report('601318.SH', use_cache=False)

    # 示例5：清理过期缓存
    # print("\n" + "="*70)
    # print("示例5：清理7天前的缓存")
    # print("="*70)
    # clear_cache(cache_dir="cache_financial", days_old=7)
