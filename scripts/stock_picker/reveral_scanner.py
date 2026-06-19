"""
V型反转策略 v2 - 修复Bug + 市场资金流判断 + 综合评分体系
带详细过程打印版本
"""

import json
import warnings
import numpy as np
import pandas as pd
import tushare as ts
from scipy import stats
from datetime import datetime, timedelta

warnings.filterwarnings('ignore')

# 设置Tushare token（需要替换为你自己的token）
ts.set_token('474912a1549b5d7e04acd729ba06cb5880a9e3624e1eaea0f301ecee')
_pro = ts.pro_api()

# 周期对应的天数映射
_PERIOD_DAYS = {
    '1mo': 30,    # 1个月约30天
    '3mo': 90,    # 3个月约90天
    '6mo': 180,   # 6个月约180天
    '1y': 365,    # 1年365天
    '2y': 730,    # 2年730天
    '5y': 1825,   # 5年1825天
}

# 市场资金流代理标的（用于判断大盘整体资金环境）
_MARKET_PROXIES = {
    'sh':    '000001.SH',   # 上证指数
    'hs300': '000300.SH',   # 沪深300指数
    'etf50': '510050.SH',   # 上证50ETF
}


class ReversalStrategy:
    """
    V型反转策略 v2

    策略逻辑：
    1. 前期下跌趋势：长期斜率小于阈值（如-0.003）
    2. 止跌确认：连续N天不创近期新低
    3. 突破信号：价格突破短期均线（如5日线）
    4. 放量确认：成交量放大到均量的1.3倍以上
    5. 资金流入：多周期资金净流入且一致性高
    6. 市场环境：大盘资金整体净流入（可选）
    7. 综合评分：加权评分达到门槛才入选
    """

    # 默认参数配置
    DEFAULT_PARAMS = {
        # ── 趋势判断相关参数 ──────────────────────────────────────
        'lookback_long':        20,      # 长期趋势计算窗口（交易日）
        'lookback_short':       10,      # 短期低点计算窗口（交易日）
        'slope_threshold':     -0.003,   # 趋势斜率阈值（负值表示下跌，-0.003表示每天下跌约0.3%）

        # ── 均线突破相关参数 ──────────────────────────────────────
        'ma_short_period':      3,       # 短期均线周期（5日均线）
        'ma_break_ratio':       0.95,    # 突破均线的幅度要求（1.01表示超过均线1%）

        # ── 成交量相关参数 ────────────────────────────────────────
        'lookback_volume':      7,      # 成交量均线计算窗口
        'volume_ratio':         1.3,     # 放量倍数要求（1.3倍）

        # ── 个股资金流向相关参数 ──────────────────────────────────
        'money_flow_days':      [3, 5, 7],  # 资金流考察周期列表（3天、5天、7天）
        'min_money_flow_ratio': 0.4,       # 周期内资金净流入天数的最小占比（60%）
        'min_consistency':      0.4,       # 资金流入与价格上涨的一致性最低值（0.4）
        'min_periods_required': 1,         # 至少需要满足多少个周期的资金流条件

        # ── 止跌确认相关参数 ──────────────────────────────────────
        'no_new_low_window':    5,         # 检查不创新低的窗口大小（交易日）
        'min_days_no_new_low':  3,         # 窗口内最少不创新低的天数

        # ── 市场资金流向相关参数（新增）────────────────────────────
        'market_flow_days':         5,     # 检查大盘资金流的天数
        'market_flow_min_ratio':    0.4,   # 大盘资金净流入天数的最小占比（40%）
        'market_flow_required':     False,  # 是否强制要求大盘资金条件（False表示跳过）

        # ── 综合评分体系相关参数（新增）────────────────────────────
        'use_scoring':  True,     # 是否启用综合评分过滤
        'min_score':    60,       # 最小评分阈值（满分100分，低于此分数不产生信号）
        'weights': {              # 各维度评分权重（总和为1）
            'trend_slope':       0.20,   # 趋势强度权重：斜率越负说明前期跌得越深，反弹空间越大
            'stabilization':     0.10,   # 止跌质量权重：不创新低天数越多说明企稳越扎实
            'volume_ratio':      0.20,   # 量比权重：放量越充分说明资金介入越积极
            'money_flow':        0.30,   # 资金流强度权重：多周期资金流入越一致越好
            'breakout_strength': 0.15,   # 突破强度权重：超出均线幅度越大说明突破越有力
            'market_env':        0.05,   # 市场环境权重：大盘资金环境越好，个股成功概率越高
        },
    }

    # 是否启用详细打印（类级别开关）
    VERBOSE = True

    def __init__(self, params: dict = None, verbose: bool = True):
        """
        初始化策略

        参数:
        -----
        params : dict, 可选
            自定义参数，会覆盖默认参数
        verbose : bool, 默认True
            是否打印详细执行过程
        """
        self.params = {**self.DEFAULT_PARAMS, **(params or {})}
        # 合并weights（允许部分覆盖）
        if params and 'weights' in params:
            self.params['weights'] = {**self.DEFAULT_PARAMS['weights'], **params['weights']}
        self.VERBOSE = verbose

        if self.VERBOSE:
            self._print_header()

    def _print_header(self):
        """打印策略初始化信息"""
        print("\n" + "=" * 100)
        print("🎯 V型反转策略 v2 初始化")
        print("=" * 100)
        print(f"策略参数:")
        print(f"  ├─ 趋势判断: {self.params['lookback_long']}天斜率 < {self.params['slope_threshold']}")
        print(f"  ├─ 止跌确认: {self.params['no_new_low_window']}天内至少{self.params['min_days_no_new_low']}天不创新低")
        print(f"  ├─ 均线突破: 突破{self.params['ma_short_period']}日均线，幅度{self.params['ma_break_ratio']*100-100:.0f}%")
        print(f"  ├─ 成交量: 放量{self.params['volume_ratio']}倍以上")
        print(f"  ├─ 资金流: 考察{self.params['money_flow_days']}天周期，流入占比>{self.params['min_money_flow_ratio']:.0%}")
        print(f"  ├─ 市场环境: {'启用' if self.params['market_flow_required'] else '禁用'}，{self.params['market_flow_days']}天流入>{self.params['market_flow_min_ratio']:.0%}")
        print(f"  └─ 综合评分: {'启用' if self.params['use_scoring'] else '禁用'}，门槛{self.params['min_score']}分")
        print("=" * 100 + "\n")

    def _log(self, msg: str, level: str = "INFO"):
        """统一日志输出"""
        if not self.VERBOSE:
            return
        prefix = {
            "INFO": "📘",
            "STEP": "🔹",
            "WARN": "⚠️",
            "SUCCESS": "✅",
            "ERROR": "❌",
            "DEBUG": "🔍"
        }.get(level, "📘")
        print(f"{prefix} {msg}")

    # ──────────────────────────────────────────────
    # 1. 数据获取
    # ──────────────────────────────────────────────

    def fetch_stock_data(self, symbol: str, period: str = '6mo') -> pd.DataFrame | None:
        """
        拉取股票日线数据（使用Tushare）

        参数:
        -----
        symbol : str
            股票代码，如 '600519.SS'
        period : str
            数据周期，可选 '1mo', '3mo', '6mo', '1y', '2y', '5y'

        返回:
        -----
        DataFrame 或 None
            包含 date, open, high, low, close, volume 列的数据框
        """
        self._log(f"开始获取股票数据: {symbol}, 周期: {period}", "STEP")

        try:
            # 转换股票代码格式（.SS -> .SH）
            ts_code = symbol.replace('.SS', '.SH')
            days = _PERIOD_DAYS.get(period, 180)
            end_date = datetime.now().strftime('%Y%m%d')
            start_date = (datetime.now() - timedelta(days=days)).strftime('%Y%m%d')

            self._log(f"  请求参数: ts_code={ts_code}, start={start_date}, end={end_date}")

            # 调用Tushare API获取日线数据
            df = _pro.daily(
                ts_code=ts_code, start_date=start_date, end_date=end_date,
                fields='trade_date,open,high,low,close,vol'
            )

            if df is None or df.empty:
                self._log(f"  未获取到数据", "ERROR")
                return None

            # 数据处理和清洗
            df = df.rename(columns={'trade_date': 'date', 'vol': 'volume'})
            df['date'] = pd.to_datetime(df['date'])
            df = df.sort_values('date').reset_index(drop=True)
            df['symbol'] = symbol

            self._log(f"  ✅ 成功获取 {len(df)} 条日线数据", "SUCCESS")
            self._log(f"     日期范围: {df['date'].min().strftime('%Y-%m-%d')} ~ {df['date'].max().strftime('%Y-%m-%d')}")
            self._log(f"     最新价格: {df['close'].iloc[-1]:.2f}")

            return df

        except Exception as e:
            self._log(f"  获取数据失败: {str(e)}", "ERROR")
            return None

    # ──────────────────────────────────────────────
    # 2. 资金流向（个股）
    # ──────────────────────────────────────────────

    def _fetch_moneyflow(self, df: pd.DataFrame, ts_code: str = None) -> pd.DataFrame | None:
        """
        从Tushare拉取个股资金流向明细数据

        参数:
        -----
        df : DataFrame
            股票日线数据
        ts_code : str, 可选
            Tushare格式的股票代码，如 '600519.SH'

        返回:
        -----
        DataFrame 或 None
            包含各类型资金买卖金额的数据框
        """
        if ts_code is None:
            symbol = df['symbol'].iloc[0] if 'symbol' in df.columns else None
            if symbol is None:
                return None
            ts_code = symbol.replace('.SS', '.SH')

        start_date = df['date'].min().strftime('%Y%m%d')
        end_date = df['date'].max().strftime('%Y%m%d')

        # 资金流向字段列表
        fields = [
            'trade_date',
            'buy_elg_amount', 'sell_elg_amount',  # 超大单买卖金额
            'buy_lg_amount',  'sell_lg_amount',   # 大单买卖金额
            'buy_md_amount',  'sell_md_amount',   # 中单买卖金额
            'buy_sm_amount',  'sell_sm_amount',   # 小单买卖金额
            'net_amount',                          # 净流入金额
        ]

        try:
            # 尝试使用 moneyflow_dc 接口（更详细）
            mf = _pro.moneyflow_dc(
                ts_code=ts_code, start_date=start_date, end_date=end_date,
                fields=fields
            )
        except Exception:
            try:
                # 降级使用 moneyflow 接口
                fields_fallback = [f for f in fields if f != 'net_amount'] + ['net_mf_amount']
                mf = _pro.moneyflow(
                    ts_code=ts_code, start_date=start_date, end_date=end_date,
                    fields=fields_fallback
                )
                mf = mf.rename(columns={'net_mf_amount': 'net_amount'})
            except Exception:
                return None

        if mf is None or mf.empty:
            return None

        mf['date'] = pd.to_datetime(mf['trade_date'])
        return mf.drop(columns=['trade_date'])

    def calculate_money_flow(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        计算个股资金流向衍生指标

        包括：
        - 各类型资金净额（超大单、大单、中单）
        - 多周期资金净流入累计
        - 多周期资金流入占比
        - 量价一致性指标

        参数:
        -----
        df : DataFrame
            包含股票日线数据的数据框

        返回:
        -----
        DataFrame
            添加了资金流向指标的数据框
        """
        self._log(f"  计算资金流向指标...", "STEP")

        df = df.copy()

        # 尝试获取真实资金流数据
        mf = self._fetch_moneyflow(df)

        if mf is not None:
            self._log(f"    使用Tushare资金流数据")
            # 合并资金流数据
            df = df.merge(mf, on='date', how='left')

            # 填充缺失值
            for col in ['buy_elg_amount', 'sell_elg_amount',
                        'buy_lg_amount',  'sell_lg_amount',
                        'buy_md_amount',  'sell_md_amount']:
                if col not in df.columns:
                    df[col] = 0

            # 计算各类型资金净额
            df['net_elg'] = df['buy_elg_amount'].fillna(0) - df['sell_elg_amount'].fillna(0)  # 超大单净额
            df['net_lg']  = df['buy_lg_amount'].fillna(0)  - df['sell_lg_amount'].fillna(0)   # 大单净额
            df['net_md']  = df['buy_md_amount'].fillna(0)  - df['sell_md_amount'].fillna(0)   # 中单净额
            df['money_flow'] = df['net_elg'] + df['net_lg'] + df['net_md']  # 主力资金净额（超大+大+中）
        else:
            self._log(f"    无法获取资金流数据，使用量价模拟", "WARN")
            # 降级：使用量价关系模拟资金流（价格上涨=资金流入，下跌=流出）
            df['price_change'] = df['close'] - df['close'].shift(1)
            df['money_flow'] = np.where(
                df['price_change'] > 0,  df['volume'],
                np.where(df['price_change'] < 0, -df['volume'], 0)
            )

        # 计算价格变化
        df['price_change'] = df['close'] - df['close'].shift(1)
        df['price_change_pct'] = df['price_change'] / df['close'].shift(1) * 100

        # 计算OBV指标（能量潮）
        df['obv'] = df['money_flow'].cumsum()

        # 计算多周期资金流指标
        for days in self.params['money_flow_days']:
            # N日资金净流入累计
            df[f'net_flow_{days}d'] = df['money_flow'].rolling(window=days).sum()

            # N日资金流入天数占比
            inflow = df['money_flow'].rolling(window=days).apply(
                lambda x: (x > 0).sum() / len(x), raw=True
            )
            df[f'inflow_ratio_{days}d'] = inflow

            # N日价格上涨天数占比
            price_up = df['price_change'].rolling(window=days).apply(
                lambda x: (x > 0).sum() / len(x), raw=True
            )
            df[f'price_up_ratio_{days}d'] = price_up

            # 量价一致性 = 资金流入占比 × 价格上涨占比
            # 值越高说明量价配合越好
            df[f'consistency_{days}d'] = inflow * price_up

        self._log(f"    ✅ 资金流向指标计算完成", "SUCCESS")
        return df

    # ──────────────────────────────────────────────
    # 3. 市场资金流向（新增）
    # ──────────────────────────────────────────────

    def fetch_market_flow(self, ref_date: datetime, days: int = 30) -> pd.DataFrame | None:
        """
        拉取大盘资金流向数据

        优先使用moneyflow_mkt接口获取全市场汇总数据，
        失败则使用上证50ETF作为代理。

        参数:
        -----
        ref_date : datetime
            参考日期（取该日期之前的数据）
        days : int
            需要获取的天数

        返回:
        -----
        DataFrame 或 None
            包含 date, net_flow, is_inflow 列的数据框
        """
        self._log(f"  获取大盘资金流向数据...", "STEP")

        end_date = ref_date.strftime('%Y%m%d')
        start_date = (ref_date - timedelta(days=days + 10)).strftime('%Y%m%d')

        # 方式1：尝试获取全市场资金流汇总（需要相应权限）
        try:
            mf = _pro.moneyflow_mkt(
                start_date=start_date, end_date=end_date,
                fields=['trade_date', 'net_amount']
            )
            if mf is not None and not mf.empty:
                mf['date'] = pd.to_datetime(mf['trade_date'])
                mf['net_flow'] = mf['net_amount']
                mf['is_inflow'] = mf['net_flow'] > 0
                self._log(f"    使用全市场资金流数据")
                return mf[['date', 'net_flow', 'is_inflow']].sort_values('date')
        except Exception as e:
            self._log(f"    全市场资金流接口调用失败: {str(e)[:50]}", "WARN")

        # 方式2：使用宽基ETF作为大盘资金流代理
        for proxy_code in ['510050.SH', '510300.SH', '159919.SZ']:
            try:
                self._log(f"    尝试使用代理: {proxy_code}")
                proxy_df_raw = _pro.daily(
                    ts_code=proxy_code, start_date=start_date, end_date=end_date,
                    fields='trade_date,close,vol'
                )
                if proxy_df_raw is None or proxy_df_raw.empty:
                    continue

                proxy_df_raw['date'] = pd.to_datetime(proxy_df_raw['trade_date'])
                proxy_df_raw = proxy_df_raw.sort_values('date').reset_index(drop=True)
                proxy_df_raw['price_chg'] = proxy_df_raw['close'].diff()

                # 尝试获取ETF的资金流数据
                mf2 = self._fetch_moneyflow(proxy_df_raw, ts_code=proxy_code)
                if mf2 is not None:
                    merged = proxy_df_raw.merge(mf2, on='date', how='left')
                    for col in ['buy_elg_amount', 'sell_elg_amount',
                                'buy_lg_amount',  'sell_lg_amount']:
                        if col not in merged.columns:
                            merged[col] = 0
                    merged['net_flow'] = (
                        (merged['buy_elg_amount'].fillna(0) - merged['sell_elg_amount'].fillna(0)) +
                        (merged['buy_lg_amount'].fillna(0)  - merged['sell_lg_amount'].fillna(0))
                    )
                else:
                    # 降级：用量价模拟
                    merged = proxy_df_raw.copy()
                    merged['net_flow'] = np.where(
                        merged['price_chg'] > 0,  merged['vol'],
                        np.where(merged['price_chg'] < 0, -merged['vol'], 0)
                    )

                merged['is_inflow'] = merged['net_flow'] > 0
                self._log(f"    使用代理ETF资金流数据")
                return merged[['date', 'net_flow', 'is_inflow']].sort_values('date')
            except Exception as e:
                self._log(f"    代理{proxy_code}失败: {str(e)[:50]}", "WARN")
                continue

        self._log(f"    无法获取市场资金流数据", "WARN")
        return None

    def _check_market_flow(self, latest_date: datetime) -> tuple[bool, float, str]:
        """
        检查大盘资金流向条件

        判断大盘整体资金环境是否适合做多。

        参数:
        -----
        latest_date : datetime
            最新日期

        返回:
        -----
        tuple (satisfied, score_ratio, detail)
            satisfied : bool - 条件是否满足
            score_ratio : float - 评分比率（0-1）
            detail : str - 详细信息
        """
        params = self.params

        # 如果配置中禁用了市场资金流判断，直接返回通过
        if not params.get('market_flow_required', True):
            self._log(f"  市场资金流判断: 已禁用（跳过）", "INFO")
            return True, 1.0, "已跳过市场资金流判断"

        n_days = params['market_flow_days']
        min_ratio = params['market_flow_min_ratio']

        self._log(f"  检查大盘资金环境: 近{n_days}天，净流入占比需≥{min_ratio:.0%}")

        # 获取市场资金流数据
        mf_df = self.fetch_market_flow(latest_date, days=n_days + 15)

        if mf_df is None or mf_df.empty:
            # 无法获取市场数据，宽松处理：默认通过，评分打0.5
            self._log(f"    市场资金流数据不可用，采用宽松处理", "WARN")
            return True, 0.5, "⚠️ 市场资金流数据不可用，默认宽松通过"

        # 取最近n_days个交易日
        recent = mf_df.sort_values('date').tail(n_days)
        if len(recent) < max(1, n_days // 2):
            self._log(f"    数据不足: {len(recent)}/{n_days}天", "WARN")
            return True, 0.5, f"⚠️ 市场资金流数据不足（{len(recent)}/{n_days}天），默认宽松通过"

        # 计算净流入天数和占比
        inflow_count = recent['is_inflow'].sum()
        inflow_ratio = inflow_count / len(recent)
        net_total = recent['net_flow'].sum()

        # 判断是否满足条件
        satisfied = inflow_ratio >= min_ratio
        score_ratio = min(inflow_ratio / max(min_ratio, 1e-9), 1.0)  # 归一化到[0,1]

        detail = (
            f"大盘近{len(recent)}天净流入{inflow_count}天 "
            f"({inflow_ratio:.0%})，合计净流入 {net_total:,.0f}，"
            f"要求 >= {min_ratio:.0%} → {'✅ 满足' if satisfied else '❌ 不满足'}"
        )

        self._log(f"    {detail}")

        return satisfied, score_ratio, detail

    # ──────────────────────────────────────────────
    # 4. 技术指标
    # ──────────────────────────────────────────────

    def _calculate_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        计算策略所需全部技术指标

        包括：
        - 趋势斜率：衡量下跌趋势强度
        - 不创新低天数：判断止跌企稳程度
        - 均线突破信号：识别反转启动点
        - 成交量指标：判断资金活跃度
        - ATR：用于止损止盈设置

        参数:
        -----
        df : DataFrame
            股票日线数据

        返回:
        -----
        DataFrame
            添加了技术指标的数据框
        """
        self._log(f"  计算技术指标...", "STEP")

        params = self.params
        close = df['close']

        # 1. 长期趋势斜率（衡量下跌趋势强度）
        # 计算N日线性回归斜率，除以均价进行归一化
        ll = params['lookback_long']
        df['trend_slope'] = close.rolling(window=ll).apply(
            lambda x: stats.linregress(np.arange(len(x)), x)[0] / x.mean()
                      if x.mean() != 0 else np.nan,
            raw=True
        )
        self._log(f"    趋势斜率计算完成（窗口{ll}天）")

        # 2. 止跌：不创新低天数
        ls = params['lookback_short']
        nlw = params['no_new_low_window']

        # 计算短期低点（10日最低价）
        df['low_10d'] = df['low'].rolling(window=ls).min()
        # 标记是否创出新低
        df['is_new_low'] = (df['low'] <= df['low_10d'].shift(1)).astype(float)
        # 计算窗口内不创新低的天数
        df['days_no_new_low'] = df['is_new_low'].rolling(window=nlw).apply(
            lambda x: (x == 0).sum(), raw=True
        )
        self._log(f"    止跌指标计算完成（窗口{nlw}天，要求≥{params['min_days_no_new_low']}天）")

        # 3. 短期均线及突破信号
        mp = params['ma_short_period']
        ratio = params['ma_break_ratio']
        df['ma_short'] = close.rolling(window=mp).mean()
        # 突破信号：价格上穿均线（今日>均线*比例，昨日≤均线*比例）
        df['break_ma'] = ((close > df['ma_short'] * ratio))
        self._log(f"    均线突破计算完成（{mp}日均线，突破幅度{ratio*100-100:.0f}%）")

        # 4. 成交量均线和量比
        lv = params['lookback_volume']
        df['volume_ma'] = df['volume'].rolling(window=lv).mean()
        df['volume_ratio_actual'] = df['volume'] / df['volume_ma']
        self._log(f"    成交量指标计算完成（窗口{lv}天，要求≥{params['volume_ratio']}倍）")

        # 5. ATR（平均真实波幅）用于止损止盈
        tr = pd.concat([
            df['high'] - df['low'],                    # 当日振幅
            (df['high'] - close.shift()).abs(),        # 最高价与昨日收盘价差
            (df['low'] - close.shift()).abs(),         # 最低价与昨日收盘价差
        ], axis=1).max(axis=1)
        df['atr'] = tr.rolling(window=14).mean()
        self._log(f"    ATR计算完成")

        # 6. 资金流向指标
        df = self.calculate_money_flow(df)

        self._log(f"    ✅ 技术指标计算完成", "SUCCESS")
        return df

    # ──────────────────────────────────────────────
    # 5. 条件构建
    # ──────────────────────────────────────────────

    def _build_conditions(self, df: pd.DataFrame):
        """
        构建5个核心条件的布尔序列

        返回:
        -----
        tuple (c_trend, c_momentum, c_reversal, c_volume, c_money_flow, signal)
            每个都是pd.Series布尔类型，signal是5个条件的交集
        """
        self._log(f"  构建策略条件...", "STEP")

        params = self.params

        # 条件1: 长期下跌趋势
        condition_trend = df['trend_slope'] < params['slope_threshold']
        trend_count = condition_trend.sum()
        self._log(f"    条件1-下跌趋势: {trend_count}/{len(df)}天满足（斜率<{params['slope_threshold']}）")

        # 条件2: 止跌确认（不创新低天数足够）
        condition_momentum = df['days_no_new_low'] >= params['min_days_no_new_low']
        momentum_count = condition_momentum.sum()
        self._log(f"    条件2-止跌确认: {momentum_count}/{len(df)}天满足（≥{params['min_days_no_new_low']}天不创新低）")

        # 条件3: 突破均线
        condition_reversal = df['break_ma']
        reversal_count = condition_reversal.sum()
        self._log(f"    条件3-均线突破: {reversal_count}/{len(df)}天满足")

        # 条件4: 成交量放大
        condition_volume = df['volume'] >= df['volume_ma'] * params['volume_ratio']
        volume_count = condition_volume.sum()
        self._log(f"    条件4-放量: {volume_count}/{len(df)}天满足（≥{params['volume_ratio']}倍）")

        # 条件5: 资金流入（多周期综合判断）
        mf_list = []
        for days in params['money_flow_days']:
            mf_cond = (
                (df[f'inflow_ratio_{days}d'] >= params['min_money_flow_ratio']) &
                (df[f'net_flow_{days}d'] > 0) &
                (df[f'consistency_{days}d'] >= params['min_consistency'])
            )
            mf_list.append(mf_cond)
            period_count = mf_cond.sum()
            self._log(f"      周期{days}天: {period_count}/{len(df)}天满足")

        # 至少满足min_periods_required个周期
        condition_money_flow = (
            pd.concat(mf_list, axis=1).sum(axis=1) >= params['min_periods_required']
        )
        mf_count = condition_money_flow.sum()
        self._log(f"    条件5-资金流入: {mf_count}/{len(df)}天满足（至少{params['min_periods_required']}个周期）")

        # 综合信号（5个条件同时满足）
        signal = (
            condition_trend &
            condition_momentum &
            condition_reversal &
            condition_volume &
            condition_money_flow
        )
        signal_count = signal.sum()
        self._log(f"    📊 综合信号: {signal_count}/{len(df)}天满足所有条件", "SUCCESS")

        return (condition_trend, condition_momentum, condition_reversal,
                condition_volume, condition_money_flow, signal)

    # ──────────────────────────────────────────────
    # 6. 综合评分（新增）
    # ──────────────────────────────────────────────

    def _compute_score(
        self,
        df: pd.DataFrame,
        idx,
        conditions: tuple,
        market_score_ratio: float = 0.5,
    ) -> tuple[float, dict]:
        """
        对单行数据计算综合评分，满分100分

        评分维度及计算方式：
        - trend_slope (20%): 斜率绝对值越大（跌得越深）→ 反弹空间越大
        - stabilization (10%): 不创新低天数 / 窗口大小 → 企稳程度
        - volume_ratio (20%): 实际量比 / (要求量比×2) → 放量程度
        - money_flow (20%): 满足资金流周期数 / 总周期数
        - breakout_strength (15%): 当前价 / 均线 - 1 → 突破力度
        - market_env (15%): 大盘资金净流入比例

        参数:
        -----
        df : DataFrame
            股票数据
        idx : int
            需要评分的行索引
        conditions : tuple
            各条件布尔序列（当前未使用，保留用于扩展）
        market_score_ratio : float
            市场环境评分比率（0-1）

        返回:
        -----
        tuple (total_score, score_detail)
            total_score : float - 总分（0-100）
            score_detail : dict - 各维度得分详情
        """
        params = self.params
        weights = params['weights']
        row = df.loc[idx]

        mf_days = params['money_flow_days']

        # ① 趋势强度评分（斜率越负得分越高）
        # 以slope_threshold的3倍为满分上限
        slope_raw = abs(float(row['trend_slope']))
        slope_max = abs(params['slope_threshold']) * 3
        trend_ratio = min(slope_raw / max(slope_max, 1e-9), 1.0)

        # ② 止跌质量评分
        stab_ratio = min(float(row['days_no_new_low']) / params['no_new_low_window'], 1.0)

        # ③ 量比评分（上限为要求倍数的2倍）
        vol_ratio = min(float(row['volume_ratio_actual']) / (params['volume_ratio'] * 2), 1.0)

        # ④ 资金流强度评分
        mf_satisfied = 0
        for d in mf_days:
            if (float(row.get(f'inflow_ratio_{d}d', 0)) >= params['min_money_flow_ratio'] and
                float(row.get(f'net_flow_{d}d', 0)) > 0 and
                float(row.get(f'consistency_{d}d', 0)) >= params['min_consistency']):
                mf_satisfied += 1
        mf_ratio = mf_satisfied / len(mf_days)

        # ⑤ 突破强度评分（超出均线幅度，上限5%）
        ma_val = float(row['ma_short'])
        close_val = float(row['close'])
        breakout_pct = (close_val / ma_val - 1) if ma_val > 0 else 0
        breakout_ratio = min(breakout_pct / 0.05, 1.0)

        # ⑥ 市场环境评分（外部传入）
        market_ratio = market_score_ratio

        # 各维度得分（0-100）
        sub_scores = {
            'trend_slope':       round(trend_ratio * 100, 1),
            'stabilization':     round(stab_ratio * 100, 1),
            'volume_ratio':      round(vol_ratio * 100, 1),
            'money_flow':        round(mf_ratio * 100, 1),
            'breakout_strength': round(breakout_ratio * 100, 1),
            'market_env':        round(market_ratio * 100, 1),
        }

        # 各维度原始比率
        ratios = {
            'trend_slope':       trend_ratio,
            'stabilization':     stab_ratio,
            'volume_ratio':      vol_ratio,
            'money_flow':        mf_ratio,
            'breakout_strength': breakout_ratio,
            'market_env':        market_ratio,
        }

        # 计算加权总分
        total = sum(
            weights.get(k, 0) * ratios[k] * 100
            for k in ratios
        )
        total = round(total, 1)

        return total, sub_scores

    # ──────────────────────────────────────────────
    # 7. Debug 输出
    # ──────────────────────────────────────────────

    def _print_debug(
        self,
        df: pd.DataFrame,
        conditions: tuple,
        market_info: tuple = None,
        score_info: tuple = None,
    ):
        """
        打印逐条件检查详情

        参数:
        -----
        df : DataFrame
            股票数据
        conditions : tuple
            各条件布尔序列
        market_info : tuple, 可选
            (satisfied, score_ratio, detail) 市场资金流信息
        score_info : tuple, 可选
            (total_score, sub_scores) 评分信息
        """
        c_trend, c_momentum, c_reversal, c_volume, c_money_flow, _ = conditions
        params = self.params
        df = df.reset_index(drop=True)
        idx = df.index[-1]  # 最新一行
        symbol = df['symbol'].iloc[-1] if 'symbol' in df.columns else 'Unknown'

        # 辅助函数：获取最新一行的布尔值
        def _ok(series):
            try:
                return bool(series.iloc[-1])
            except Exception:
                return bool(series)

        # 构建各条件的详细信息
        cond_list = [
            {
                'name': '长期下跌趋势',
                'ok': _ok(c_trend),
                'details': [
                    f"   趋势斜率: {df.loc[idx, 'trend_slope']:.6f}",
                    f"   要求阈值: < {params['slope_threshold']}",
                    f"   {params['lookback_long']}天累计{'下跌' if df.loc[idx,'trend_slope']<0 else '上涨'}约 "
                    f"{abs(df.loc[idx,'trend_slope'] * params['lookback_long']):.4f}",
                ]
            },
            {
                'name': '止跌信号',
                'ok': _ok(c_momentum),
                'details': [
                    f"   不创新低天数: {df.loc[idx,'days_no_new_low']:.0f} / {params['no_new_low_window']} 天",
                    f"   要求: >= {params['min_days_no_new_low']} 天",
                ]
            },
            {
                'name': '突破均线',
                'ok': _ok(c_reversal),
                'details': [
                    f"   当前价格: {df.loc[idx,'close']:.2f}  {params['ma_short_period']}日均线: {df.loc[idx,'ma_short']:.2f}",
                    f"   相对均线: {(df.loc[idx,'close']/df.loc[idx,'ma_short']-1)*100:.2f}%",
                    f"   是否突破: {'是' if _ok(c_reversal) else '否'}",
                ]
            },
            {
                'name': '成交量放大',
                'ok': _ok(c_volume),
                'details': [
                    f"   实际量比: {df.loc[idx,'volume_ratio_actual']:.2f}x  "
                    f"要求: >= {params['volume_ratio']}x",
                    f"   成交量: {df.loc[idx,'volume']:,.0f}  "
                    f"{params['lookback_volume']}日均量: {df.loc[idx,'volume_ma']:,.0f}",
                ]
            },
            {
                'name': '个股资金流入',
                'ok': _ok(c_money_flow),
                'details': [
                    f"   要求: {params['money_flow_days']} 中至少 "
                    f"{params['min_periods_required']} 个周期满足",
                ] + [
                    f"   📅 {d}天: 流入{df.loc[idx,f'inflow_ratio_{d}d']:.0%} | "
                    f"净流入{df.loc[idx,f'net_flow_{d}d']:,.0f} | "
                    f"一致性{df.loc[idx,f'consistency_{d}d']:.3f}"
                    for d in params['money_flow_days']
                ]
            },
        ]

        print("\n" + "=" * 100)
        print(f"📊 股票: {symbol} - V型反转策略 v2 条件详情（最新数据）")
        print("=" * 100)

        # 打印各条件
        for i, c in enumerate(cond_list, 1):
            print(f"\n{'✅' if c['ok'] else '❌'} 条件{i} - {c['name']}: "
                  f"{'满足' if c['ok'] else '不满足'}")
            for line in c['details']:
                print(line)

        # 市场资金流条件
        if market_info:
            mkt_ok, mkt_ratio, mkt_detail = market_info
            print(f"\n{'✅' if mkt_ok else '❌'} 条件6 - 市场资金环境: "
                  f"{'满足' if mkt_ok else '不满足'}")
            print(f"   {mkt_detail}")

        # 综合评分
        if score_info:
            total_score, sub_scores = score_info
            min_score = params['min_score']
            print(f"\n{'─'*100}")
            print(f"📈 综合评分: {total_score:.1f} / 100  "
                  f"（门槛 {min_score}  → {'✅ 达标' if total_score >= min_score else '❌ 未达标'}）")
            for k, v in sub_scores.items():
                w = params['weights'].get(k, 0)
                # 中文名称映射
                name_map = {
                    'trend_slope': '趋势强度',
                    'stabilization': '止跌质量',
                    'volume_ratio': '量比',
                    'money_flow': '资金流强度',
                    'breakout_strength': '突破强度',
                    'market_env': '市场环境',
                }
                cn_name = name_map.get(k, k)
                print(f"   {cn_name:<12} {v:5.1f}分  权重 {w:.0%}  "
                      f"贡献 {v * w:5.1f}分")

        # 最终结果
        all_ok = all(c['ok'] for c in cond_list)
        if market_info:
            all_ok = all_ok and market_info[0]
        if score_info and params.get('use_scoring'):
            all_ok = all_ok and (score_info[0] >= params['min_score'])

        print(f"\n{'='*100}")
        print(f"🎯 最终结果: "
              f"{'✅✅✅ 所有条件满足，产生买入信号！' if all_ok else '❌ 部分条件不满足，无信号'}")
        print("=" * 100 + "\n")

    # ──────────────────────────────────────────────
    # 8. 信号打包（含市场流 & 评分）
    # ──────────────────────────────────────────────

    def _build_signals(
        self,
        df: pd.DataFrame,
        conditions: tuple,
        market_info: tuple = None,
    ) -> pd.DataFrame:
        """
        提取信号行，附加止损止盈、条件详情、信号强度、评分

        参数:
        -----
        df : DataFrame
            股票数据（已计算指标）
        conditions : tuple
            各条件布尔序列
        market_info : tuple, 可选
            (satisfied, score_ratio, detail) 市场资金流信息

        返回:
        -----
        DataFrame
            包含所有信号的DataFrame，无信号时返回空DataFrame
        """
        c_trend, c_momentum, c_reversal, c_volume, c_money_flow, signal = conditions
        params = self.params
        mf_days = params['money_flow_days']

        self._log(f"  提取信号...", "STEP")

        # 市场资金流过滤
        if market_info and params.get('market_flow_required', True):
            mkt_ok = market_info[0]
            if not mkt_ok:
                self._log(f"    市场资金流条件不满足，无信号", "WARN")
                return pd.DataFrame()
            self._log(f"    市场资金流条件满足")

        # 提取信号行
        signals = df[signal].copy()
        if signals.empty:
            self._log(f"    无符合条件的信号行", "WARN")
            return pd.DataFrame()

        self._log(f"    发现 {len(signals)} 个潜在信号")

        # 添加基础信号信息
        signals['strategy'] = 'V型反转'
        signals['signal_price'] = signals['close']
        signals['stop_loss'] = signals['signal_price'] - 2 * signals['atr']  # 止损 = 价格 - 2倍ATR
        signals['take_profit'] = signals['signal_price'] + 3 * signals['atr']  # 止盈 = 价格 + 3倍ATR

        # 市场评分比率
        mkt_score_ratio = market_info[1] if market_info else 0.5

        # 动态取中间周期用于强度计算
        mid_days = mf_days[len(mf_days) // 2] if mf_days else mf_days[0]

        signal_count = 0
        for idx in signals.index:
            # 计算综合评分
            total_score, sub_scores = self._compute_score(
                df, idx, conditions, market_score_ratio=mkt_score_ratio
            )
            signals.loc[idx, 'score'] = total_score

            # 构建条件详情JSON
            mkt_detail = market_info[2] if market_info else "未检查"
            summary = {
                '条件1_趋势': {
                    '是否满足': bool(c_trend.loc[idx]),
                    '趋势斜率': float(df.loc[idx, 'trend_slope']),
                    '要求阈值': float(params['slope_threshold'])
                },
                '条件2_止跌': {
                    '是否满足': bool(c_momentum.loc[idx]),
                    '不创新低天数': int(df.loc[idx, 'days_no_new_low']),
                    '要求天数': int(params['min_days_no_new_low'])
                },
                '条件3_突破均线': {
                    '是否满足': bool(c_reversal.loc[idx]),
                    '当前价格': float(df.loc[idx, 'close']),
                    '均线价格': float(df.loc[idx, 'ma_short'])
                },
                '条件4_成交量': {
                    '是否满足': bool(c_volume.loc[idx]),
                    '实际倍数': float(df.loc[idx, 'volume_ratio_actual']),
                    '要求倍数': float(params['volume_ratio'])
                },
                '条件5_资金流': {
                    '是否满足': bool(c_money_flow.loc[idx]),
                    '子条件': {
                        f'{d}天': {
                            '流入占比': float(df.loc[idx, f'inflow_ratio_{d}d']),
                            '净流入': float(df.loc[idx, f'net_flow_{d}d']),
                            '一致性': float(df.loc[idx, f'consistency_{d}d']),
                        }
                        for d in mf_days
                    }
                },
                '条件6_市场资金': {
                    '是否满足': market_info[0] if market_info else True,
                    '详情': mkt_detail
                },
                '综合评分': {
                    '总分': total_score,
                    '明细': sub_scores,
                    '门槛': params['min_score'],
                    '是否达标': total_score >= params['min_score']
                },
            }
            signals.loc[idx, 'conditions_detail'] = json.dumps(
                summary, ensure_ascii=False, indent=2
            )
            signal_count += 1

        # 计算信号强度（0-1之间）
        inflow_col = f'inflow_ratio_{mid_days}d'
        consist_col = f'consistency_{mid_days}d'
        signals['signal_strength'] = (
            df.loc[signals.index, consist_col].fillna(0) * 0.5 +
            (df.loc[signals.index, 'volume'] / df.loc[signals.index, 'volume_ma']).fillna(0) * 0.3 +
            df.loc[signals.index, inflow_col].fillna(0) * 0.2
        )

        self._log(f"    计算信号强度完成（基于{mid_days}天周期）")

        # 评分过滤
        if params.get('use_scoring'):
            before_filter = len(signals)
            signals = signals[signals['score'] >= params['min_score']]
            after_filter = len(signals)
            self._log(f"    评分过滤: {before_filter} → {after_filter} 个信号（门槛{params['min_score']}分）")

        self._log(f"    ✅ 最终生成 {len(signals)} 个信号", "SUCCESS")
        return signals

    # ──────────────────────────────────────────────
    # 9. 公开入口
    # ──────────────────────────────────────────────

    def find_signals(
        self,
        stock_data: pd.DataFrame,
        only_latest: bool = True,
        debug: bool = False,
    ) -> pd.DataFrame:
        """
        对已有DataFrame运行V型反转策略

        参数:
        -----
        stock_data : DataFrame
            包含 date/open/high/low/close/volume/symbol 列的DataFrame
        only_latest : bool, 默认True
            True时只返回最新一行的信号
        debug : bool, 默认False
            True时打印详细的逐条件检查

        返回:
        -----
        DataFrame
            包含信号的DataFrame，无信号时返回空DataFrame
        """
        self._log(f"运行策略分析...", "STEP")

        # 数据预处理
        df = stock_data.copy().sort_values('date').reset_index(drop=True)
        self._log(f"  数据行数: {len(df)}")

        # 计算技术指标
        df = self._calculate_indicators(df)

        # 构建条件
        conditions = self._build_conditions(df)

        # 获取市场资金流信息
        latest_date = df['date'].iloc[-1]
        market_info = self._check_market_flow(latest_date)

        # Debug输出
        if debug:
            idx_last = df.index[-1]
            score_info = self._compute_score(
                df, idx_last, conditions, market_score_ratio=market_info[1]
            )
            self._print_debug(df, conditions, market_info, score_info)

        # 提取信号
        signals = self._build_signals(df, conditions, market_info)

        if signals.empty:
            self._log(f"未发现任何信号", "WARN")
            return pd.DataFrame()

        # 只返回最新信号
        if only_latest:
            latest_idx = df.index[-1]
            if latest_idx in signals.index:
                result = signals.loc[[latest_idx]]
                self._log(f"返回最新信号: 日期={df.loc[latest_idx, 'date'].strftime('%Y-%m-%d')}, 价格={df.loc[latest_idx, 'close']:.2f}", "SUCCESS")
                return result
            else:
                self._log(f"最新行无信号", "INFO")
                return pd.DataFrame()

        return signals

    def analyze(
        self,
        symbol: str,
        period: str = '6mo',
        only_latest: bool = True,
        debug: bool = False,
    ) -> dict | None:
        """
        拉取数据 → 运行策略 → 返回信号字典

        这是策略的主入口函数。

        参数:
        -----
        symbol : str
            股票代码，如 '600519.SS'
        period : str
            数据周期，可选 '1mo', '3mo', '6mo', '1y', '2y', '5y'
        only_latest : bool, 默认True
            是否只返回最新信号
        debug : bool, 默认False
            是否打印详细调试信息

        返回:
        -----
        dict 或 None
            包含信号信息的字典，无信号时返回None
        """
        print(f"\n{'='*100}")
        print(f"🔍 开始分析股票: {symbol}")
        print(f"{'='*100}")

        # 拉取数据
        df = self.fetch_stock_data(symbol, period)
        if df is None:
            print(f"❌ 无法获取数据: {symbol}")
            return None

        # 运行策略
        signals = self.find_signals(df, only_latest=only_latest, debug=debug)

        if signals.empty:
            print(f"\n❌ 未发现符合条件的信号: {symbol}\n")
            return None

        # 转换结果
        result = signals.iloc[-1].to_dict()
        result['symbol'] = symbol
        result['latest_price'] = df['close'].iloc[-1]

        print(f"\n{'='*100}")
        print(f"🎉 发现信号!")
        print(f"{'='*100}")
        print(f"  股票: {result['symbol']}")
        print(f"  信号日期: {result.get('date', 'N/A')}")
        print(f"  信号价格: {result['signal_price']:.2f}")
        print(f"  最新价格: {result['latest_price']:.2f}")
        print(f"  止损价: {result['stop_loss']:.2f}")
        print(f"  止盈价: {result['take_profit']:.2f}")
        print(f"  信号强度: {result.get('signal_strength', 0):.4f}")
        print(f"  综合评分: {result.get('score', 'N/A')}")
        print(f"{'='*100}\n")

        return result


# ──────────────────────────────────────────────
# 使用示例
# ──────────────────────────────────────────────
if __name__ == '__main__':
    # 创建策略实例（verbose=True开启详细打印）
    strategy = ReversalStrategy(verbose=True)

    # 测试多个股票
    test_stocks = [
        '600519.SS',  # 贵州茅台
        '000858.SZ',  # 五粮液
        '002475.SZ',  # 立讯精密
        '300750.SZ',  # 宁德时代
    ]

    for stock in test_stocks:
        result = strategy.analyze(stock, period='6mo', debug=True)
        if result:
            print(f"\n✅ 信号详情: {result}")
        else:
            print(f"\n❌ {stock} 无信号")
        print("\n" + "="*100 + "\n")
