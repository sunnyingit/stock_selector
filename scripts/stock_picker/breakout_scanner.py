"""
强势突破策略 - 精简版（移除突破近期高点 & 大盘资金流条件）
逻辑与原版一致，已移除以下条件：
  3. 突破近期高点（已移除）
  8. 大盘资金流入（已移除）

保留条件：
  1. 长期上涨趋势  — trend_slope_long > min_trend_slope
                     AND close > ma_{trend_ma_period} * (1 + trend_ma_buffer)
  2. 短期回调整理  — min_pullback_pct <= pullback_pct <= max_pullback_pct
  4. 成交量放大    — volume > volume_ma * breakout_volume_ratio
  5. 资金流入      — inflow_ratio_{money_flow_days}d >= min_money_flow_ratio
                     AND consistency_{money_flow_days}d >= min_consistency
  6. 经常创新高    — new_high_count >= min_new_high_count
  7. 近期拉升强度  — 7天涨幅≥min_7d_gain 且 7天内最大涨幅≥min_max_gain 且 处于高位

综合评分制（可选）：
  - use_scoring = True 时，对所有条件进行加权评分
"""

import json
import warnings
import numpy as np
import pandas as pd
import tushare as ts
from scipy import stats
from datetime import datetime, timedelta
from typing import Optional

warnings.filterwarnings('ignore')

ts.set_token('474912a1549b5d7e04acd729ba06cb5880a9e3624e1eaea0f301ecee')
_pro = ts.pro_api()

_PERIOD_DAYS = {
    '1mo': 30, '3mo': 90, '6mo': 180,
    '1y': 365, '2y': 730, '5y': 1825,
}


class BreakoutStrategy:
    """
    强势突破策略（精简版）

    选股逻辑（七个条件全部满足才产生信号）：
      1. 长期上涨趋势  — trend_slope_long > min_trend_slope
                       AND close > ma_{trend_ma_period} * (1 + trend_ma_buffer)
      2. 短期回调整理  — min_pullback_pct <= pullback_pct <= max_pullback_pct
      3. 【已移除】突破近期高点
      4. 成交量放大    — volume > volume_ma * breakout_volume_ratio
      5. 资金流入      — inflow_ratio_{money_flow_days}d >= min_money_flow_ratio
                         AND consistency_{money_flow_days}d >= min_consistency
      6. 经常创新高    — new_high_count >= min_new_high_count
      7. 近期拉升强度  — 7天涨幅≥min_7d_gain 且 7天内最大涨幅≥min_max_gain 且 处于高位
      8. 【已移除】大盘资金流入

    综合评分制（可选）：
      - use_scoring = True 时，对所有条件进行加权评分
    """

    DEFAULT_PARAMS = {
        # ═══════════════════════════════════════════════════════════════
        # 一、趋势判断
        # ═══════════════════════════════════════════════════════════════
        'lookback_trend':        30,
        'min_trend_slope':       0.003,
        'trend_ma_period':       7,
        'trend_ma_buffer':       0.02,

        # ═══════════════════════════════════════════════════════════════
        # 二、回调整理
        # ═══════════════════════════════════════════════════════════════
        'pullback_days':         10,
        'min_pullback_pct':      0,
        'max_pullback_pct':      0.08,

        # ═══════════════════════════════════════════════════════════════
        # 三、成交量
        # ═══════════════════════════════════════════════════════════════
        'breakout_volume_ratio': 1.6,
        'volume_ma_period':      20,

        # ═══════════════════════════════════════════════════════════════
        # 四、创新高频率
        # ═══════════════════════════════════════════════════════════════
        'new_high_lookback':     20,
        'min_new_high_count':    3,

        # ═══════════════════════════════════════════════════════════════
        # 五、资金流向（个股）
        # ═══════════════════════════════════════════════════════════════
        'money_flow_days':       5,
        'min_money_flow_ratio':  0.5,
        'min_consistency':       0.4,

        # ═══════════════════════════════════════════════════════════════
        # 六、近期拉升强度
        # ═══════════════════════════════════════════════════════════════
        'pullup_period':         7,
        'min_7d_gain':           0.1,
        'min_max_gain':          0.8,
        'min_close_position':    0.95,
        'min_pullup_conditions': 2,

        # ═══════════════════════════════════════════════════════════════
        # 七、综合评分
        # ═══════════════════════════════════════════════════════════════
        'use_scoring':           True,
        'weights': {
            'trend_slope':       0.15,
            'pullback':          0.05,
            'volume_ratio':      0.15,
            'new_high_count':    0.20,
            'money_flow':        0.20,
            'pullup_strength':   0.25,
        },
        'min_score':             60,
    }

    def __init__(self, params: dict = None):
        self.params = {**self.DEFAULT_PARAMS, **(params or {})}

    def reset_market_flow_cache(self):
        """
        兼容性方法：大盘资金流功能已移除，此方法为空。
        保留此方法是为了兼容旧版 stock_scanner.py 的调用。
        """
        pass

    # ──────────────────────────────────────────────
    # 1. 数据获取
    # ──────────────────────────────────────────────

    def fetch_stock_data(self, symbol: str, period: str = '6mo') -> Optional[pd.DataFrame]:
        """拉取日线数据（tushare 前复权）"""
        try:
            ts_code = symbol.replace('.SS', '.SH')
            days = _PERIOD_DAYS.get(period, 180)
            end_date = datetime.now().strftime('%Y%m%d')
            start_date = (datetime.now() - timedelta(days=days)).strftime('%Y%m%d')

            df = _pro.daily(
                ts_code=ts_code, start_date=start_date, end_date=end_date,
                fields='trade_date,open,high,low,close,vol'
            )
            if df is None or df.empty:
                return None

            df = df.rename(columns={'trade_date': 'date', 'vol': 'volume'})
            df['date'] = pd.to_datetime(df['date'])
            df = df.sort_values('date').reset_index(drop=True)
            df['symbol'] = symbol
            return df
        except Exception:
            return None

    # ──────────────────────────────────────────────
    # 2. 资金流向（个股）
    # ──────────────────────────────────────────────

    def _fetch_moneyflow(self, df: pd.DataFrame) -> Optional[pd.DataFrame]:
        """从 tushare 拉取资金流向明细，两个接口都失败则返回 None"""
        symbol = df['symbol'].iloc[0] if 'symbol' in df.columns else None
        if symbol is None:
            return None

        ts_code = symbol.replace('.SS', '.SH')
        start_date = df['date'].min().strftime('%Y%m%d')
        end_date = df['date'].max().strftime('%Y%m%d')

        try:
            mf = _pro.moneyflow_dc(
                ts_code=ts_code, start_date=start_date, end_date=end_date,
                fields=['trade_date',
                        'buy_elg_amount', 'sell_elg_amount',
                        'buy_lg_amount', 'sell_lg_amount',
                        'buy_md_amount', 'sell_md_amount',
                        'buy_sm_amount', 'sell_sm_amount',
                        'net_amount']
            )
        except Exception:
            try:
                mf = _pro.moneyflow(
                    ts_code=ts_code, start_date=start_date, end_date=end_date,
                    fields=['trade_date',
                            'buy_elg_amount', 'sell_elg_amount',
                            'buy_lg_amount', 'sell_lg_amount',
                            'buy_md_amount', 'sell_md_amount',
                            'net_mf_amount']
                )
                mf = mf.rename(columns={'net_mf_amount': 'net_amount'})
            except Exception:
                return None

        if mf is None or mf.empty:
            return None

        mf['date'] = pd.to_datetime(mf['trade_date'])
        return mf.drop(columns=['trade_date'])

    def calculate_money_flow(self, df: pd.DataFrame) -> pd.DataFrame:
        """计算个股资金流向衍生指标"""
        df = df.copy()
        mf = self._fetch_moneyflow(df)

        if mf is not None:
            df = df.merge(mf, on='date', how='left')
            for col in ['buy_elg_amount', 'sell_elg_amount',
                        'buy_lg_amount', 'sell_lg_amount',
                        'buy_md_amount', 'sell_md_amount']:
                if col not in df.columns:
                    df[col] = 0
            df['net_elg'] = df['buy_elg_amount'].fillna(0) - df['sell_elg_amount'].fillna(0)
            df['net_lg'] = df['buy_lg_amount'].fillna(0) - df['sell_lg_amount'].fillna(0)
            df['net_md'] = df['buy_md_amount'].fillna(0) - df['sell_md_amount'].fillna(0)
            df['money_flow'] = df['net_elg'] + df['net_lg'] + df['net_md']
        else:
            df['price_change'] = df['close'] - df['close'].shift(1)
            df['money_flow'] = np.where(
                df['price_change'] > 0, df['volume'],
                np.where(df['price_change'] < 0, -df['volume'], 0)
            )

        df['price_change'] = df['close'] - df['close'].shift(1)
        df['price_change_pct'] = df['price_change'] / df['close'].shift(1) * 100
        df['obv'] = df['money_flow'].cumsum()

        days = self.params['money_flow_days']
        df[f'net_flow_{days}d'] = df['money_flow'].rolling(window=days).sum()
        inflow = df['money_flow'].rolling(window=days).apply(
            lambda x: (x > 0).sum() / len(x), raw=True
        )
        df[f'inflow_ratio_{days}d'] = inflow
        price_up = df['price_change'].rolling(window=days).apply(
            lambda x: (x > 0).sum() / len(x), raw=True
        )
        df[f'price_up_ratio_{days}d'] = price_up
        df[f'consistency_{days}d'] = inflow * price_up

        return df

    # ──────────────────────────────────────────────
    # 3. 技术指标
    # ──────────────────────────────────────────────

    @staticmethod
    def _calculate_atr(high, low, close, period=14):
        tr = pd.concat([
            high - low,
            (high - close.shift()).abs(),
            (low - close.shift()).abs(),
        ], axis=1).max(axis=1)
        return tr.rolling(window=period).mean()

    def _calculate_pullup_strength(self, df: pd.DataFrame) -> pd.DataFrame:
        """计算近期拉升强度指标"""
        params = self.params
        period = params.get('pullup_period', 7)

        df['close_7d_ago'] = df['close'].shift(period)
        df['high_7d'] = df['high'].rolling(window=period).max()
        df['gain_7d'] = (df['close'] - df['close_7d_ago']) / df['close_7d_ago']
        df['max_gain_7d'] = (df['high_7d'] - df['close_7d_ago']) / df['close_7d_ago']
        df['close_position_7d'] = df['close'] / df['high_7d']

        cond1 = df['gain_7d'] >= params.get('min_7d_gain', 0.05)
        cond2 = df['max_gain_7d'] >= params.get('min_max_gain', 0.08)
        cond3 = df['close_position_7d'] >= params.get('min_close_position', 0.95)

        df['pullup_conditions_met'] = cond1.astype(int) + cond2.astype(int) + cond3.astype(int)
        df['is_strong_pullup'] = df['pullup_conditions_met'] >= params.get('min_pullup_conditions', 2)

        return df

    def _calculate_indicators(self, df: pd.DataFrame) -> pd.DataFrame:
        """计算策略所需全部技术指标"""
        params = self.params
        close = df['close']

        for p in [20, 30, 60]:
            df[f'ma{p}'] = close.rolling(window=p).mean()

        tp = params['trend_ma_period']
        df[f'ma{tp}'] = close.rolling(window=tp).mean()
        lt = params['lookback_trend']
        df['trend_slope_long'] = close.rolling(window=lt).apply(
            lambda x: stats.linregress(np.arange(len(x)), x)[0]
            if len(x) == lt else np.nan, raw=False
        )

        pd_days = params['pullback_days']
        df['high_recent'] = df['high'].rolling(window=pd_days).max()
        df['pullback_pct'] = (df['high_recent'] - close) / df['high_recent']

        vmp = params['volume_ma_period']
        df['volume_ma'] = df['volume'].rolling(window=vmp).mean()
        df['volume_ratio_actual'] = df['volume'] / df['volume_ma']

        nhl = params['new_high_lookback']
        df['is_new_high'] = close >= df['high'].rolling(window=1).max().shift(1).fillna(0)
        df['new_high_count'] = df['is_new_high'].rolling(window=nhl).sum()

        df['atr'] = self._calculate_atr(df['high'], df['low'], close)
        df = self.calculate_money_flow(df)
        df = self._calculate_pullup_strength(df)

        return df

    # ──────────────────────────────────────────────
    # 4. 条件构建（精简版，移除条件3和条件8）
    # ──────────────────────────────────────────────

    def _build_conditions(self, df: pd.DataFrame):
        """
        构建七个条件，返回 (条件1,2,4,5,6,7, signal)
        已移除：条件3（突破近期高点）、条件8（大盘资金流）
        """
        params = self.params
        close = df['close']
        tp = params['trend_ma_period']
        mfd = params['money_flow_days']
        buffer = params['trend_ma_buffer']

        # 条件1：长期上涨趋势
        condition_uptrend = (
            (df['trend_slope_long'] > params['min_trend_slope']) &
            (close > df[f'ma{tp}'] * (1 + buffer))
        )

        # 条件2：短期回调整理
        condition_pullback = (
            (df['pullback_pct'] >= params['min_pullback_pct']) &
            (df['pullback_pct'] <= params['max_pullback_pct'])
        )

        # 条件3：已移除（突破近期高点）

        # 条件4：成交量放大
        condition_volume = df['volume'] > df['volume_ma'] * params['breakout_volume_ratio']

        # 条件5：个股资金流入
        condition_money_flow = (
            (df[f'inflow_ratio_{mfd}d'] >= params['min_money_flow_ratio']) &
            (df[f'consistency_{mfd}d'] >= params['min_consistency'])
        )

        # 条件6：经常创新高
        condition_frequent_high = df['new_high_count'] >= params['min_new_high_count']

        # 条件7：近期拉升强度
        condition_pullup = df['is_strong_pullup']

        # 条件8：已移除（大盘资金流）

        # 最终信号：七个条件同时满足（条件3和条件8已移除）
        signal = (
            condition_uptrend &
            condition_pullback &
            condition_volume &
            condition_money_flow &
            condition_frequent_high &
            condition_pullup
        )

        return (condition_uptrend, condition_pullback, condition_volume,
                condition_money_flow, condition_frequent_high,
                condition_pullup, signal)

    # ──────────────────────────────────────────────
    # 5. 综合评分计算（精简版，移除大盘评分项）
    # ──────────────────────────────────────────────

    def _calculate_score(self, df: pd.DataFrame, idx) -> float:
        """计算综合评分（0-100分）"""
        params = self.params
        weights = params['weights']
        score = 0.0

        # 1. 趋势斜率
        slope = df.loc[idx, 'trend_slope_long']
        max_slope = 0.01
        slope_score = min(100, max(0, slope / max_slope * 100))
        score += slope_score * weights.get('trend_slope', 0.15)

        # 2. 回调幅度
        pullback = df.loc[idx, 'pullback_pct']
        ideal_pullback = 0.05
        if pullback <= ideal_pullback:
            pullback_score = 100 * (pullback / ideal_pullback) if ideal_pullback > 0 else 100
        else:
            pullback_score = max(0, 100 * (1 - (pullback - ideal_pullback) / ideal_pullback))
        score += pullback_score * weights.get('pullback', 0.05)

        # 3. 成交量放量
        volume_ratio = df.loc[idx, 'volume_ratio_actual']
        volume_score = min(100, (volume_ratio / params['breakout_volume_ratio']) * 100)
        score += volume_score * weights.get('volume_ratio', 0.15)

        # 4. 创新高频率
        new_high_count = df.loc[idx, 'new_high_count']
        new_high_score = min(100, (new_high_count / params['min_new_high_count']) * 100)
        score += new_high_score * weights.get('new_high_count', 0.20)

        # 5. 个股资金流向
        mfd = params['money_flow_days']
        inflow_ratio = df.loc[idx, f'inflow_ratio_{mfd}d']
        consistency = df.loc[idx, f'consistency_{mfd}d']
        inflow_score = min(100, (inflow_ratio / params['min_money_flow_ratio']) * 100)
        consistency_score = min(100, (consistency / params['min_consistency']) * 100)
        money_flow_score = (inflow_score + consistency_score) / 2
        score += money_flow_score * weights.get('money_flow', 0.20)

        # 6. 拉升强度
        pullup_conditions_met = df.loc[idx, 'pullup_conditions_met']
        pullup_score = (pullup_conditions_met / params['min_pullup_conditions']) * 100
        score += pullup_score * weights.get('pullup_strength', 0.25)

        return score

    # ──────────────────────────────────────────────
    # 6. Debug 输出（精简版）
    # ──────────────────────────────────────────────

    def _print_debug(self, df: pd.DataFrame, conditions: tuple):
        """打印逐条件检查详情"""
        (c_uptrend, c_pullback, c_volume,
         c_money_flow, c_frequent_high, c_pullup, _) = conditions
        params = self.params
        idx = df.index[-1]
        symbol = df['symbol'].iloc[-1] if 'symbol' in df.columns else 'Unknown'

        lt = params['lookback_trend']
        tp = params['trend_ma_period']
        pd_days = params['pullback_days']
        vmp = params['volume_ma_period']
        nhl = params['new_high_lookback']
        mfd = params['money_flow_days']
        buffer = params['trend_ma_buffer']

        cond_list = [
            {
                'name': '长期上涨趋势',
                'satisfied': c_uptrend,
                'details': [
                    f"   趋势斜率: {df.loc[idx, 'trend_slope_long']:.6f}",
                    f"   要求斜率: > {params['min_trend_slope']}（基于{lt}天回看窗口）",
                    f"   当前价格: {df.loc[idx, 'close']:.2f} 元",
                    f"   {tp}日均线: {df.loc[idx, f'ma{tp}']:.2f} 元",
                    f"   价格需高于均线 {buffer*100:.0f}%: "
                    f"{df.loc[idx, f'ma{tp}'] * (1 + buffer):.2f} 元",
                ]
            },
            {
                'name': '短期回调整理',
                'satisfied': c_pullback,
                'details': [
                    f"   {pd_days}天内最高价: {df.loc[idx, 'high_recent']:.2f} 元",
                    f"   当前回调幅度: {df.loc[idx, 'pullback_pct']:.2%}",
                    f"   要求范围: {params['min_pullback_pct']:.0%} - {params['max_pullback_pct']:.0%}",
                ]
            },
            {
                'name': '成交量放大',
                'satisfied': c_volume,
                'details': [
                    f"   当前成交量: {df.loc[idx, 'volume']:,.0f}",
                    f"   {vmp}日平均量: {df.loc[idx, 'volume_ma']:,.0f}",
                    f"   实际倍数: {df.loc[idx, 'volume_ratio_actual']:.2f}x",
                    f"   要求倍数: >= {params['breakout_volume_ratio']}x",
                ]
            },
            {
                'name': '个股资金流入',
                'satisfied': c_money_flow,
                'details': [
                    f"   {mfd}天流入占比: {df.loc[idx, f'inflow_ratio_{mfd}d']:.2%}",
                    f"   要求流入占比: >= {params['min_money_flow_ratio']:.0%}",
                    f"   价量一致性: {df.loc[idx, f'consistency_{mfd}d']:.3f}",
                    f"   要求一致性: >= {params['min_consistency']:.2f}",
                ]
            },
            {
                'name': '经常创新高',
                'satisfied': c_frequent_high,
                'details': [
                    f"   {nhl}天内创新高次数: {df.loc[idx, 'new_high_count']:.0f} 次",
                    f"   要求次数: >= {params['min_new_high_count']} 次",
                ]
            },
            {
                'name': '近期拉升强度',
                'satisfied': c_pullup,
                'details': [
                    f"   7天涨幅: {df.loc[idx, 'gain_7d']:.2%}",
                    f"   7日内最大涨幅: {df.loc[idx, 'max_gain_7d']:.2%}",
                    f"   当前价/7日高点: {df.loc[idx, 'close_position_7d']:.2%}",
                    f"   满足子条件数: {df.loc[idx, 'pullup_conditions_met']:.0f}/{params['min_pullup_conditions']}",
                ]
            },
        ]

        print("\n" + "=" * 100)
        print(f"📊 股票: {symbol} - 强势突破策略 条件详情 (最新数据)")
        print("=" * 100)
        for i, c in enumerate(cond_list, 1):
            ok = bool(c['satisfied'].loc[idx]) if idx in c['satisfied'].index else False
            print(f"\n✓ 条件{i} - {c['name']}: {'✅ 满足' if ok else '❌ 不满足'}")
            for line in c['details']:
                print(line)

        if self.params['use_scoring']:
            score = self._calculate_score(df, idx)
            print(f"\n📈 综合评分: {score:.1f} / 100")
            print(f"   最低要求: >= {self.params['min_score']}")
            print(f"   评分结果: {'✅ 通过' if score >= self.params['min_score'] else '❌ 未通过'}")

        all_ok = all(
            bool(c['satisfied'].loc[idx]) for c in cond_list if idx in c['satisfied'].index
        )
        print(f"\n{'=' * 100}")
        print(f"🎯 最终结果: {'✅✅✅ 所有条件满足，产生买入信号！' if all_ok else '❌ 部分条件不满足，无信号'}")
        print("=" * 100 + "\n")

    # ──────────────────────────────────────────────
    # 7. 信号打包（精简版）
    # ──────────────────────────────────────────────

    def _build_signals(self, df: pd.DataFrame, conditions: tuple) -> pd.DataFrame:
        """提取信号行，附加止损止盈、conditions_detail、signal_strength"""
        (c_uptrend, c_pullback, c_volume,
         c_money_flow, c_frequent_high, c_pullup, signal) = conditions
        params = self.params
        mfd = params['money_flow_days']
        nhl = params['new_high_lookback']

        signals = df[signal].copy()
        if signals.empty:
            return pd.DataFrame()

        signals['strategy'] = '强势突破'
        signals['signal_price'] = signals['close']
        signals['stop_loss'] = signals['signal_price'] - 2.5 * signals['atr']
        signals['take_profit'] = signals['signal_price'] + 5 * signals['atr']

        for idx in signals.index:
            summary = {
                '条件1_长期趋势': {
                    '是否满足': bool(c_uptrend.loc[idx]),
                    '趋势斜率': float(df.loc[idx, 'trend_slope_long']),
                    '要求斜率': float(params['min_trend_slope']),
                },
                '条件2_短期回调': {
                    '是否满足': bool(c_pullback.loc[idx]),
                    '回调幅度': float(df.loc[idx, 'pullback_pct']),
                    '要求范围': f"{params['min_pullback_pct']:.0%} - {params['max_pullback_pct']:.0%}",
                },
                '条件3_成交量': {
                    '是否满足': bool(c_volume.loc[idx]),
                    '实际倍数': float(df.loc[idx, 'volume_ratio_actual']),
                    '要求倍数': float(params['breakout_volume_ratio']),
                },
                '条件4_个股资金流': {
                    '是否满足': bool(c_money_flow.loc[idx]),
                    f'{mfd}天流入占比': float(df.loc[idx, f'inflow_ratio_{mfd}d']),
                    '价量一致性': float(df.loc[idx, f'consistency_{mfd}d']),
                },
                '条件5_创新高': {
                    '是否满足': bool(c_frequent_high.loc[idx]),
                    f'{nhl}天创新高次数': int(df.loc[idx, 'new_high_count']),
                    '要求次数': int(params['min_new_high_count']),
                },
                '条件6_拉升强度': {
                    '是否满足': bool(c_pullup.loc[idx]),
                    '7天涨幅': float(df.loc[idx, 'gain_7d']),
                    '7日最大涨幅': float(df.loc[idx, 'max_gain_7d']),
                    '价格位置': float(df.loc[idx, 'close_position_7d']),
                },
            }
            signals.loc[idx, 'conditions_detail'] = json.dumps(
                summary, ensure_ascii=False, indent=2
            )

        if params['use_scoring']:
            for idx in signals.index:
                signals.loc[idx, 'signal_score'] = self._calculate_score(df, idx)
            signals = signals.sort_values('signal_score', ascending=False)

        signals['signal_strength'] = (
            (df.loc[signals.index, 'new_high_count'] / nhl) * 0.20 +
            df.loc[signals.index, f'consistency_{mfd}d'].fillna(0) * 0.30 +
            (df.loc[signals.index, 'volume'] / df.loc[signals.index, 'volume_ma'].fillna(1)) * 0.20 +
            df.loc[signals.index, 'pullup_conditions_met'].fillna(0) / params['min_pullup_conditions'] * 0.30
        )

        return signals

    # ──────────────────────────────────────────────
    # 8. 公开入口
    # ──────────────────────────────────────────────

    def find_signals(
        self,
        stock_data: pd.DataFrame,
        only_latest: bool = True,
        debug: bool = False,
    ) -> pd.DataFrame:
        """
        对已有 DataFrame 运行强势突破策略

        Parameters
        ----------
        stock_data  : 含 date/open/high/low/close/volume/symbol 的 DataFrame
        only_latest : True 时只返回最新一行信号
        debug       : True 时打印逐条件检查详情
        """
        df = stock_data.copy().sort_values('date').reset_index(drop=True)
        df = self._calculate_indicators(df)
        conditions = self._build_conditions(df)

        if debug:
            self._print_debug(df, conditions)

        signals = self._build_signals(df, conditions)

        if only_latest:
            latest_idx = df.index[-1]
            if latest_idx in signals.index:
                return signals.loc[[latest_idx]]
            return pd.DataFrame()

        return signals

    def analyze(
        self,
        symbol: str,
        period: str = '6mo',
        only_latest: bool = True,
        debug: bool = False,
    ) -> Optional[dict]:
        """拉取数据 → 运行策略 → 返回信号字典，无信号返回 None"""
        df = self.fetch_stock_data(symbol, period)
        if df is None:
            print(f"❌ 无法获取数据: {symbol}")
            return None

        signals = self.find_signals(df, only_latest=only_latest, debug=debug)
        if signals.empty:
            return None

        result = signals.iloc[-1].to_dict()
        result['symbol'] = symbol
        return result


# ══════════════════════════════════════════════════════════════════
# 使用示例
# ══════════════════════════════════════════════════════════════════
if __name__ == '__main__':

    # ── 示例1：使用默认参数 ──────────────────────────────────────
    strategy = BreakoutStrategy()

    # 分析单只股票（debug=True 可看到逐条件详情）
    result = strategy.analyze('600519.SH', period='6mo', debug=True)
    print("信号结果:", result)

    # ── 示例2：自定义参数 ────────────────────────────────────────
    custom_params = {
        'min_trend_slope': 0.005,
        'min_new_high_count': 4,
        'min_score': 80,
    }
    strategy2 = BreakoutStrategy(params=custom_params)
    result2 = strategy2.analyze('000858.SZ', period='6mo', debug=True)

    # ── 示例3：批量扫描 ─────────────────────────────────────────
    batch_strategy = BreakoutStrategy()
    symbols = ['600519.SH', '000858.SZ', '601318.SH', '000333.SZ']

    for sym in symbols:
        r = batch_strategy.analyze(sym, period='6mo')
        if r:
            print(f"✅ {sym}: 产生信号，评分 {r.get('signal_score', 'N/A'):.1f}")
        else:
            print(f"❌ {sym}: 无信号")
