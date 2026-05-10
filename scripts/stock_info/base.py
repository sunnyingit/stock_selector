import tushare as ts
import pandas as pd
from datetime import datetime, timedelta
import json
import os
import hashlib

# 初始化接口（替换为你的Token）
pro = ts.pro_api('474912a1549b5d7e04acd729ba06cb5880a9e3624e1eaea0f301ecee')

class StockDataCache:
    """股票数据缓存管理器"""

    def __init__(self, cache_dir='cache_base'):
        self.cache_dir = cache_dir
        if not os.path.exists(cache_dir):
            os.makedirs(cache_dir)

    def _get_cache_key(self, ts_code):
        """生成缓存键"""
        return hashlib.md5(ts_code.encode()).hexdigest()

    def _get_cache_path(self, cache_key):
        """获取缓存文件路径"""
        return os.path.join(self.cache_dir, f"{cache_key}.json")

    def get(self, ts_code, max_age_hours=24):
        """获取缓存数据"""
        cache_key = self._get_cache_key(ts_code)
        cache_path = self._get_cache_path(cache_key)

        if os.path.exists(cache_path):
            file_time = datetime.fromtimestamp(os.path.getmtime(cache_path))
            if datetime.now() - file_time < timedelta(hours=max_age_hours):
                try:
                    with open(cache_path, 'r', encoding='utf-8') as f:
                        return json.load(f)
                except:
                    return None
        return None

    def set(self, ts_code, data):
        """保存缓存数据"""
        cache_key = self._get_cache_key(ts_code)
        cache_path = self._get_cache_path(cache_key)

        try:
            # 转换DataFrame为可序列化格式
            serializable_data = {}
            for key, value in data.items():
                if isinstance(value, pd.DataFrame):
                    serializable_data[key] = {
                        'type': 'dataframe',
                        'data': value.to_dict('records'),
                        'columns': list(value.columns)
                    }
                elif isinstance(value, dict):
                    serializable_data[key] = {
                        'type': 'dict',
                        'data': value
                    }
                else:
                    serializable_data[key] = {
                        'type': 'other',
                        'data': value
                    }

            with open(cache_path, 'w', encoding='utf-8') as f:
                json.dump(serializable_data, f, ensure_ascii=False, indent=2)
            return True
        except:
            return False

    def clear(self, ts_code=None):
        """清空缓存"""
        if ts_code:
            cache_key = self._get_cache_key(ts_code)
            cache_path = self._get_cache_path(cache_key)
            if os.path.exists(cache_path):
                os.remove(cache_path)
        else:
            for file in os.listdir(self.cache_dir):
                os.remove(os.path.join(self.cache_dir, file))


class StockDataAnalyzer:
    """股票数据分析器（简化版）"""

    def __init__(self, cache_enabled=True, cache_age_hours=24):
        self.cache = StockDataCache() if cache_enabled else None
        self.cache_enabled = cache_enabled
        self.cache_age_hours = cache_age_hours

    def _restore_from_cache(self, cached_data):
        """从缓存恢复数据"""
        result = {}
        for key, value in cached_data.items():
            if value['type'] == 'dataframe':
                result[key] = pd.DataFrame(value['data'])
            elif value['type'] == 'dict':
                result[key] = value['data']
            else:
                result[key] = value['data']
        return result

    def get_stock_comprehensive_data(self, ts_code, days_back=15, force_refresh=False):
        """
        获取股票的综合数据

        Parameters:
        -----------
        ts_code : str
            股票代码，如 '000001.SZ'
        days_back : int
            向前追溯的天数（默认15天）
        force_refresh : bool
            是否强制刷新缓存（默认False）

        Returns:
        --------
        dict : 包含所有数据的字典
        """

        # 检查缓存
        if self.cache_enabled and not force_refresh:
            print(f"检查缓存...")
            cached_data = self.cache.get(ts_code, max_age_hours=self.cache_age_hours)
            if cached_data:
                print(f"✓ 从缓存加载数据")
                return self._restore_from_cache(cached_data)

        print(f"从API获取数据...")

        # 获取交易日历
        def get_trading_dates():
            today = datetime.now().strftime('%Y%m%d')
            try:
                trade_cal = pro.trade_cal(exchange='SSE', start_date=today, end_date=today)
                if not trade_cal.empty:
                    latest_trade_date = trade_cal[trade_cal['is_open']==1]['cal_date'].values[0]
                else:
                    latest_trade_date = today
            except:
                latest_trade_date = today

            start_date_obj = datetime.strptime(latest_trade_date, '%Y%m%d') - timedelta(days=days_back+7)
            start_date = start_date_obj.strftime('%Y%m%d')
            return start_date, latest_trade_date

        start_date, latest_date = get_trading_dates()

        result = {
            'ts_code': ts_code,
            'daily_data': None,
            'latest_price': None,
            'volume_ratio': None,
            'weekly_ma7': None,
            'shareholder_trade': None,
            'company_info': None,
            'update_time': datetime.now().strftime('%Y-%m-%d %H:%M:%S')
        }

        try:
            # 1. 获取日线数据
            df_daily = pro.daily(ts_code=ts_code, start_date=start_date, end_date=latest_date,
                                fields='ts_code,trade_date,open,high,low,close,vol,amount')
            if not df_daily.empty:
                df_daily = df_daily.sort_values('trade_date')
                result['daily_data'] = df_daily
                result['latest_price'] = df_daily.iloc[-1]['close']
                print(f"✓ 日线数据: {len(df_daily)}条, 最新价: {result['latest_price']}")

            # 2. 获取量比、市值、PE、PB
            try:
                df_basic = pro.daily_basic(ts_code=ts_code, trade_date=latest_date,
                                          fields='volume_ratio,total_mv,circ_mv,pe_ttm,pb,pct_chg,pre_close')
                if not df_basic.empty:
                    row = df_basic.iloc[0]
                    result['volume_ratio'] = row.get('volume_ratio')
                    result['total_mv']     = row.get('total_mv')    # 万元
                    result['circ_mv']      = row.get('circ_mv')     # 万元
                    result['pe_ttm']       = row.get('pe_ttm')
                    result['pb']           = row.get('pb')
                    result['pct_chg']      = row.get('pct_chg')
                    result['pre_close']    = row.get('pre_close')
                    print(f"✓ 量比: {result['volume_ratio']}, 总市值: {result['total_mv']}万")
            except Exception as e:
                print(f"⚠ 量比/市值获取失败: {str(e)}")

            # 3. 获取7周线
            try:
                df_weekly = pro.weekly(ts_code=ts_code, start_date=start_date, end_date=latest_date,
                                      fields='trade_date,close')
                if not df_weekly.empty:
                    df_weekly = df_weekly.sort_values('trade_date')
                    df_weekly['MA7'] = df_weekly['close'].rolling(window=7).mean()
                    result['weekly_ma7'] = df_weekly
                    print(f"✓ 周线数据: {len(df_weekly)}条")
            except Exception as e:
                print(f"⚠ 周线获取失败: {str(e)}")

            # 4. 获取股东增减持
            try:
                three_months_ago = (datetime.now() - timedelta(days=90)).strftime('%Y%m%d')
                df_trade = pro.stk_holdertrade(ts_code=ts_code, start_date=three_months_ago, end_date=latest_date,
                                              fields='ann_date,holder_name,in_de,change_vol,change_ratio')
                if not df_trade.empty:
                    result['shareholder_trade'] = df_trade
                    print(f"✓ 股东增减持: {len(df_trade)}条")
            except Exception as e:
                print(f"⚠ 股东增减持获取失败: {str(e)}")

            # 5. 获取公司信息
            try:
                df_company = pro.stock_company(ts_code=ts_code,
                                              fields='com_name,main_business,business_scope,introduction,employees')
                if not df_company.empty:
                    result['company_info'] = df_company.iloc[0].to_dict()
                    print(f"✓ 公司信息: {result['company_info'].get('com_name', 'N/A')}")
            except Exception as e:
                # 降级获取基础信息
                try:
                    df_basic = pro.stock_basic(ts_code=ts_code, fields='name,industry,area')
                    if not df_basic.empty:
                        result['company_info'] = df_basic.iloc[0].to_dict()
                        print(f"✓ 基础信息: {result['company_info'].get('name', 'N/A')}")
                except:
                    print(f"⚠ 公司信息获取失败")

            # 保存到缓存
            if self.cache_enabled:
                self.cache.set(ts_code, result)
                print(f"✓ 已保存到缓存")

            print("="*50)
            print("数据获取完成！")

        except Exception as e:
            result['error'] = str(e)
            print(f"❌ 获取失败: {str(e)}")

        return result

    def clear_cache(self, ts_code=None):
        """清空缓存"""
        if self.cache_enabled:
            self.cache.clear(ts_code)
            print(f"✓ 已清空缓存")


# 使用示例
if __name__ == "__main__":
    analyzer = StockDataAnalyzer(cache_enabled=True, cache_age_hours=24)

    # 获取数据
    data = analyzer.get_stock_comprehensive_data('000001.SZ', days_back=15)

    # 查看结果
    if 'error' not in data:
        print(f"\n📊 {data['ts_code']} 数据汇总:")
        print(f"  最新价格: {data['latest_price']}")
        print(f"  量比: {data['volume_ratio'] or '暂无'}")
        print(f"  更新时间: {data['update_time']}")

        if data['company_info']:
            print(f"\n🏢 公司信息:")
            for key, value in data['company_info'].items():
                if value and str(value).strip():
                    print(f"  {key}: {str(value)[:80]}")

        if data['daily_data'] is not None:
            print(f"\n📈 日线数据（最近5天）:")
            print(data['daily_data'][['trade_date', 'close', 'vol']].tail())

        if data['weekly_ma7'] is not None:
            print(f"\n📊 周线MA7（最近3周）:")
            print(data['weekly_ma7'][['trade_date', 'close', 'MA7']].tail(3))

        if data['shareholder_trade'] is not None and not data['shareholder_trade'].empty:
            print(f"\n👥 股东增减持:")
            print(data['shareholder_trade'].head(3))
    else:
        print(f"❌ 错误: {data['error']}")

    # 第二次调用（从缓存读取）
    print("\n" + "="*50)
    print("第二次调用（从缓存）:")
    data2 = analyzer.get_stock_comprehensive_data('000001.SZ')
