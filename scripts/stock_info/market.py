import tushare as ts
import pandas as pd
from datetime import datetime, timedelta

pro = ts.pro_api('474912a1549b5d7e04acd729ba06cb5880a9e3624e1eaea0f301ecee')

def _latest_trade_date(anchor: str | None = None) -> str:
    """返回 anchor 日期（含）之前最近一个交易日，默认从今天往前找。"""
    if anchor is None:
        anchor = datetime.now().strftime('%Y%m%d')
    start = (datetime.strptime(anchor, '%Y%m%d') - timedelta(days=10)).strftime('%Y%m%d')
    try:
        cal = pro.trade_cal(exchange='SSE', start_date=start, end_date=anchor)
        open_days = cal[cal['is_open'] == 1]['cal_date'].sort_values(ascending=False)
        if not open_days.empty:
            return open_days.iloc[0]
    except Exception:
        pass
    return anchor


def get_stock_valuation_metrics(ts_code, trade_date=None):
    """
    获取股票估值指标，包含：
      P/E、P/E(TTM)、P/B、总市值、流通市值、股息率、换手率、量比、ROE、
      最新价、涨跌额、涨跌幅、52周高/低、成交量/额

    trade_date 默认自动取最近交易日，非交易日不会返回空数据。
    """
    trade_date = _latest_trade_date(trade_date)
    print(f"[估值指标] 使用交易日: {trade_date}")

    result = {
        'trade_date': trade_date,
        # 估值
        'pe': None, 'pe_ttm': None, 'pb': None,
        # 市值（亿元）
        'total_mv': None, 'circ_mv': None,
        # 股息
        'dv_ratio': None, 'dv_ttm': None,
        # 交易
        'turnover_rate': None, 'volume_ratio': None,
        # 盈利
        'roe': None, 'roe_ttm': None,
        # 行情
        'latest_price': None, 'change': None, 'pct_chg': None, 'pre_close': None,
        'high_52w': None, 'low_52w': None, 'pct_from_high': None, 'pct_from_low': None,
        'volume': None, 'amount': None,
        'beta': None,
    }

    # 1. 每日指标：P/E、P/E(TTM)、P/B、总市值、股息率、换手率、量比
    try:
        df_basic = pro.daily_basic(
            ts_code=ts_code,
            trade_date=trade_date,
            fields='ts_code,pe,pe_ttm,pb,total_mv,circ_mv,dv_ratio,dv_ttm,turnover_rate,volume_ratio'
        )
        if not df_basic.empty:
            row = df_basic.iloc[0]
            result['pe']           = row['pe']
            result['pe_ttm']       = row['pe_ttm']
            result['pb']           = row['pb']
            result['total_mv']     = row['total_mv'] / 10000  # 万元 → 亿元
            result['circ_mv']      = row['circ_mv']  / 10000
            result['dv_ratio']     = row['dv_ratio']
            result['dv_ttm']       = row['dv_ttm']
            result['turnover_rate']= row['turnover_rate']
            result['volume_ratio'] = row['volume_ratio']
            print(f"✓ P/E(TTM): {result['pe_ttm']}, P/B: {result['pb']}, "
                  f"总市值: {result['total_mv']:.0f}亿, 股息率: {result['dv_ttm']}%, "
                  f"换手率: {result['turnover_rate']}%")
        else:
            print(f"⚠ daily_basic 返回空（trade_date={trade_date}）")
    except Exception as e:
        print(f"⚠ daily_basic 获取失败: {e}")

    # 2. 获取ROE（从财务指标）
    try:
        df_fina = pro.fina_indicator(
            ts_code=ts_code,
            fields='ts_code,end_date,roe,roe_ttm'
        )
        if not df_fina.empty:
            result['roe'] = df_fina.iloc[0]['roe']
            result['roe_ttm'] = df_fina.iloc[0]['roe_ttm']
            print(f"✓ ROE: {result['roe']}%")
    except Exception as e:
        print(f"⚠ fina_indicator获取失败（需2000积分）: {e}")

    # 3. 获取日线行情（含涨跌额、涨跌幅）
    try:
        # 获取近一年日线数据（用于计算52周高低和最新涨跌幅）
        end_date = datetime.now().strftime('%Y%m%d')
        start_date = (datetime.now() - timedelta(days=400)).strftime('%Y%m%d')

        df_daily = pro.daily(
            ts_code=ts_code,
            start_date=start_date,
            end_date=end_date,
            fields='trade_date,open,high,low,close,pre_close,change,pct_chg,vol,amount'
        )

        if not df_daily.empty:
            # 按日期正序排列
            df_daily = df_daily.sort_values('trade_date')

            # 最新交易日数据
            latest = df_daily.iloc[-1]
            result['latest_price'] = latest['close']
            result['change'] = latest['change']           # 涨跌额
            result['pct_chg'] = latest['pct_chg']         # 涨跌幅(%)
            result['pre_close'] = latest['pre_close']     # 昨收价

            # 52周高/低
            result['high_52w'] = df_daily['high'].max()
            result['low_52w'] = df_daily['low'].min()
            result['pct_from_high'] = (latest['close'] - result['high_52w']) / result['high_52w'] * 100
            result['pct_from_low'] = (latest['close'] - result['low_52w']) / result['low_52w'] * 100

            # 今日成交量（手）和成交额（千元）
            result['volume'] = latest['vol']
            result['amount'] = latest['amount']

            print(f"✓ 最新价: {result['latest_price']}, 涨跌幅: {result['pct_chg']}%")
            print(f"✓ 52周高: {result['high_52w']}, 52周低: {result['low_52w']}")
    except Exception as e:
        print(f"⚠ 日线数据获取失败: {e}")

    # 4. Beta系数（Tushare无直接字段）
    result['beta'] = None
    result['beta_note'] = 'Beta系数需基于历史收益率与指数回归计算'

    return result


# 使用示例
if __name__ == "__main__":
    metrics = get_stock_valuation_metrics('000001.SZ')

    print("\n" + "="*50)
    print("估值指标汇总")
    print("="*50)
    for key, value in metrics.items():
        print(f"{key}: {value}")
