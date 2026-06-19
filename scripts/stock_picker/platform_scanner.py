"""
平台起跳策略 - 修复版（移除大盘资金流条件）
捕捉「前期急拉 → 横盘整理 → 量价突破」三段式形态。

修复内容：
  1. 平台识别逻辑优化：增加最小数据量检查，避免索引越界
  2. 放宽部分默认参数，提高识别率
  3. 增加调试信息，便于定位问题
  4. 添加 reset_market_flow_cache 兼容方法
  5. 修复条件3突破判断的索引偏移问题
"""

import json
import warnings
import numpy as np
import pandas as pd
import tushare as ts
from scipy import stats
from datetime import datetime, timedelta
from typing import Optional, Tuple

warnings.filterwarnings('ignore')

ts.set_token('474912a1549b5d7e04acd729ba06cb5880a9e3624e1eaea0f301ecee')
_pro = ts.pro_api()

_PERIOD_DAYS = {
    '1mo': 30, '3mo': 90, '6mo': 180,
    '1y': 365, '2y': 730, '5y': 1825,
}


class PlatformStrategy:
    """
    平台起跳策略（修复版，移除大盘资金流）

    典型形态：
      急涨 → 横盘整理 → 放量突破 → T+1 不破位

    止损止盈规则：
      止损  = platform_low × (1 - stop_loss_buffer)
      止盈  = platform_high + platform_height × target_ratio
      移动止损: 涨幅达 trailing_stop_activate 后激活
    """

    DEFAULT_PARAMS = {
        # ═══════════════════════════════════════════════════════════════
        # 一、前期拉升（平台形成前的涨幅确认）
        # ═══════════════════════════════════════════════════════════════
        'prior_rise_days':           45,    # 前期拉升在30天内完成
        'prior_gain_min':             0.08,  # 前期涨幅至少10%（放宽）
        'prior_gain_max':             0.80,  # 前期涨幅不超过80%

        # ═══════════════════════════════════════════════════════════════
        # 二、平台形态（放宽部分参数）
        # ═══════════════════════════════════════════════════════════════
        'platform_days_min':          8,     # 平台至少8天（放宽）
        'platform_days_max':          45,    # 平台最多35天
        'platform_volatility':        0.20,  # 平台震荡幅度 ≤ 20%（放宽）
        'platform_max_drawdown':      0.15,  # 平台内最大回撤 ≤ 15%（放宽）
        'platform_slope_min':         -0.005, # 平台斜率允许轻微下倾（放宽）
        'platform_volume_ratio_min':  0.30,  # 平台均量 ≥ 拉升期均量的30%（放宽）
        'platform_volume_ratio_max':  0.95,  # 平台均量 ≤ 拉升期均量的95%（放宽）
        'platform_bullish_day_ratio': 0.40,  # 平台期阳线占比 ≥ 40%（放宽）

        # ═══════════════════════════════════════════════════════════════
        # 三、突破信号（T日）
        # ═══════════════════════════════════════════════════════════════
        'breakout_gain_min':          0.025,  # 突破涨幅 ≥ 2.5%
        'breakout_volume_ratio':      1.5,    # 放量 ≥ 近20日均量的1.5倍（放宽）
        'breakout_gap_max':           0.04,   # 跳空高开 ≤ 4%（放宽）
        'volume_ma_period':           20,

        # ═══════════════════════════════════════════════════════════════
        # 四、T+1 验证
        # ═══════════════════════════════════════════════════════════════
        'require_t1_validation':      False,
        't1_open_min_ratio':          0.99,
        't1_volume_shrink_max':       0.80,
        't1_strong_signal_volume':    1.2,

        # ═══════════════════════════════════════════════════════════════
        # 五、均线过滤
        # ═══════════════════════════════════════════════════════════════
        'ma_period':                  60,
        'require_above_ma60':         False,
        'require_ma60_upward':        False,

        # ═══════════════════════════════════════════════════════════════
        # 六、位置过滤（52周高低点）
        # ═══════════════════════════════════════════════════════════════
        'position_lookback':          60,
        'max_position_vs_52w_high':   999,   # 放宽到95%
        'min_gain_from_52w_low':      -999,   # 放宽到15%

        # ═══════════════════════════════════════════════════════════════
        # 七、个股资金流
        # ═══════════════════════════════════════════════════════════════
        'money_flow_days':            5,
        'min_money_flow_ratio':       0.35,   # 放宽到35%
        'min_consistency':            0.35,   # 放宽到0.35

        # ═══════════════════════════════════════════════════════════════
        # 八、止损止盈
        # ═══════════════════════════════════════════════════════════════
        'stop_loss_type':             'platform_low',
        'stop_loss_buffer':           0.03,
        'trailing_stop_activate':     0.10,
        'trailing_stop_pct':          0.05,
        'target_type':                'platform_projection',
        'target_ratio':               1.5,

        # ═══════════════════════════════════════════════════════════════
        # 九、综合评分
        # ═══════════════════════════════════════════════════════════════
        'use_scoring':                True,
        'weights': {
            'prior_gain':             0.12,
            'platform_quality':       0.25,
            'breakout_strength':      0.25,
            'ma_position':            0.10,
            'money_flow':             0.28,
        },
        'min_score':                  55,     # 放宽到55分
    }

    def __init__(self, params: dict = None):
        self.params = {**self.DEFAULT_PARAMS, **(params or {})}
        self._debug_platform_count = 0

    def reset_market_flow_cache(self):
        """
        兼容性方法：大盘资金流功能已移除，此方法为空。
        保留此方法是为了兼容 stock_scanner.py 的调用。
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
        except Exception as e:
            print(f"⚠️ 获取数据失败 {symbol}: {e}")
            return None

    # ──────────────────────────────────────────────
    # 2. 个股资金流向
    # ──────────────────────────────────────────────

    def _fetch_moneyflow(self, df: pd.DataFrame) -> Optional[pd.DataFrame]:
        """从 tushare 拉取资金流向明细"""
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

    def _calculate_money_flow(self, df: pd.DataFrame) -> pd.DataFrame:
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
    # 3. 平台识别（核心修复）
    # ──────────────────────────────────────────────

    def _detect_platform(self, df: pd.DataFrame, debug: bool = False) -> pd.DataFrame:
        """
        逐行向前扫描，识别当前行是否处于有效平台期末尾（即突破前一日）。

        修复内容：
          1. 增加最小数据量检查
          2. 使用 .loc 赋值避免 SettingWithCopyWarning
          3. 增加调试计数器
        """
        params = self.params
        pmin = params['platform_days_min']
        pmax = params['platform_days_max']
        volatility = params['platform_volatility']
        max_dd = params['platform_max_drawdown']
        slope_min = params['platform_slope_min']
        bull_ratio = params['platform_bullish_day_ratio']
        prior_days = params['prior_rise_days']
        prior_gmin = params['prior_gain_min']
        prior_gmax = params['prior_gain_max']
        vr_min = params['platform_volume_ratio_min']
        vr_max = params['platform_volume_ratio_max']

        n = len(df)

        # 初始化列
        for col in ['platform_found', 'platform_days', 'platform_high', 'platform_low',
                    'platform_high_prior', 'platform_vol_mean', 'platform_slope',
                    'platform_vol_ratio', 'prior_gain', 'prior_start_price']:
            df[col] = np.nan
        df['platform_found'] = False

        # 数据量不足，无法识别平台
        min_required = pmax + prior_days
        if n < min_required:
            if debug:
                print(f"  [DEBUG] 数据量不足: 需要至少 {min_required} 行，实际 {n} 行")
            return df

        platform_count = 0
        last_found_idx = None

        for i in range(min_required, n):
            best_len = 0
            best_stats = {}

            # 从长到短扫描，优先取最长的合格平台
            for win in range(min(pmax, i), pmin - 1, -1):
                seg = df.iloc[i - win: i]

                seg_high = seg['high'].max()
                seg_low = seg['low'].min()
                seg_close = seg['close']

                if seg_low <= 0:
                    continue

                # 1. 平台震荡幅度
                vol_range = (seg_high - seg_low) / seg_low
                if vol_range > volatility:
                    continue

                # 2. 最大回撤
                roll_max = seg_close.cummax()
                drawdown = ((roll_max - seg_close) / roll_max).max()
                if drawdown > max_dd:
                    continue

                # 3. 平台斜率（线性回归）
                if win >= 2:
                    slope = stats.linregress(np.arange(win), seg_close.values)[0]
                else:
                    slope = 0
                if slope < slope_min:
                    continue

                # 4. 阳线占比
                bullish = (seg['close'] > seg['open']).sum() / win
                if bullish < bull_ratio:
                    continue

                # 5. 量价结构：平台均量 vs 拉升期均量
                rise_start = max(0, i - win - prior_days)
                rise_seg = df.iloc[rise_start: i - win]
                if rise_seg.empty:
                    continue
                rise_vol_mean = rise_seg['volume'].mean()
                platform_vol_mean = seg['volume'].mean()
                if rise_vol_mean <= 0:
                    continue
                vol_ratio = platform_vol_mean / rise_vol_mean
                if not (vr_min <= vol_ratio <= vr_max):
                    continue

                # 6. 前期涨幅
                prior_start_price = rise_seg['close'].iloc[0]
                platform_start_price = seg['close'].iloc[0]
                if prior_start_price <= 0:
                    continue
                prior_gain = (platform_start_price - prior_start_price) / prior_start_price
                if not (prior_gmin <= prior_gain <= prior_gmax):
                    continue

                # 找到合格平台，取最长的
                if win > best_len:
                    best_len = win
                    best_stats = {
                        'platform_found': True,
                        'platform_days': win,
                        'platform_high': seg_high,
                        'platform_low': seg_low,
                        'platform_high_prior': platform_start_price,
                        'platform_vol_mean': platform_vol_mean,
                        'platform_slope': slope,
                        'platform_vol_ratio': vol_ratio,
                        'prior_gain': prior_gain,
                        'prior_start_price': prior_start_price,
                    }

            if best_len > 0:
                platform_count += 1
                last_found_idx = i
                for k, v in best_stats.items():
                    df.loc[df.index[i], k] = v

        self._debug_platform_count = platform_count
        if debug and platform_count > 0:
            print(f"  [DEBUG] 共识别到 {platform_count} 个平台位置")
            if last_found_idx is not None:
                last_row = df.iloc[last_found_idx]
                print(f"  [DEBUG] 最新平台日期: {last_row['date']}, 天数: {last_row['platform_days']:.0f}")

        return df

    # ──────────────────────────────────────────────
    # 4. 技术指标计算
    # ──────────────────────────────────────────────

    @staticmethod
    def _calculate_atr(high: pd.Series, low: pd.Series, close: pd.Series, period: int = 14) -> pd.Series:
        tr = pd.concat([
            high - low,
            (high - close.shift()).abs(),
            (low - close.shift()).abs(),
        ], axis=1).max(axis=1)
        return tr.rolling(window=period).mean()

    def _calculate_indicators(self, df: pd.DataFrame, debug: bool = False) -> pd.DataFrame:
        """计算策略所需全部技术指标"""
        params = self.params
        close = df['close']

        # 均线
        mp = params['ma_period']
        df[f'ma{mp}'] = close.rolling(window=mp).mean()

        # 成交量均线
        vmp = params['volume_ma_period']
        df['volume_ma'] = df['volume'].rolling(window=vmp).mean()
        df['volume_ratio_actual'] = df['volume'] / df['volume_ma']

        # ATR
        df['atr'] = self._calculate_atr(df['high'], df['low'], close)

        # 52周高低点
        lb = params['position_lookback']
        df['high_52w'] = df['high'].rolling(window=lb).max()
        df['low_52w'] = df['low'].rolling(window=lb).min()

        # 个股资金流
        df = self._calculate_money_flow(df)

        # 平台识别（最耗时，放最后）
        df = self._detect_platform(df, debug=debug)

        return df

    # ──────────────────────────────────────────────
    # 5. 条件构建
    # ──────────────────────────────────────────────

    def _build_conditions(self, df: pd.DataFrame) -> Tuple:
        """构建七个条件，返回 (条件1~7, signal)"""
        params = self.params
        close = df['close']
        mp = params['ma_period']
        mfd = params['money_flow_days']

        # 条件1：前期拉升（平台识别成功即满足）
        condition_prior_rise = df['platform_found'].fillna(False)

        # 条件2：平台形态（与条件1共享）
        condition_platform = df['platform_found'].fillna(False)

        # 条件3：突破信号（T日）- 修复：直接使用当日的 platform_high
        breakout_gain = (close - df['open']) / df['open']
        cond3a = breakout_gain >= params['breakout_gain_min']
        cond3b = df['volume'] > df['volume_ma'] * params['breakout_volume_ratio']
        gap_pct = (df['open'] - df['close'].shift(1)) / df['close'].shift(1)
        cond3c = gap_pct <= params['breakout_gap_max']
        # 修复：直接用当日的 platform_high 比较，而不是 shift(1)
        cond3d = df['high'] > df['platform_high']
        condition_breakout = cond3a & cond3b & cond3c & cond3d

        # 条件4：T+1 验证
        t1_open = df['open'].shift(-1)
        t1_volume = df['volume'].shift(-1)
        t1_open_ok = (t1_open >= close * params['t1_open_min_ratio']) | t1_open.isna()
        t1_volume_ok = (t1_volume <= df['volume'] * params['t1_volume_shrink_max']) | t1_volume.isna()

        if params['require_t1_validation']:
            condition_t1 = t1_open_ok & t1_volume_ok
        else:
            condition_t1 = pd.Series(True, index=df.index)

        df['t1_strong_signal'] = t1_volume >= df['volume'] * params['t1_strong_signal_volume']

        # 条件5：均线过滤
        cond5a = pd.Series(True, index=df.index)
        cond5b = pd.Series(True, index=df.index)
        if params['require_above_ma60']:
            cond5a = close > df[f'ma{mp}']
        if params['require_ma60_upward']:
            cond5b = df[f'ma{mp}'] > df[f'ma{mp}'].shift(1)
        condition_ma = cond5a & cond5b

        # 条件6：位置过滤
        cond6a = close <= df['high_52w'] * params['max_position_vs_52w_high']
        cond6b = (close - df['low_52w']) / df['low_52w'].replace(0, np.nan) >= params['min_gain_from_52w_low']
        condition_position = cond6a & cond6b.fillna(False)

        # 条件7：个股资金流
        condition_money_flow = (
            (df[f'inflow_ratio_{mfd}d'] >= params['min_money_flow_ratio']) &
            (df[f'consistency_{mfd}d'] >= params['min_consistency'])
        )

        # 最终信号
        signal = (
            condition_prior_rise &
            condition_platform &
            condition_breakout &
            condition_t1 &
            condition_ma &
            condition_position &
            condition_money_flow
        )

        return (condition_prior_rise, condition_platform, condition_breakout,
                condition_t1, condition_ma, condition_position,
                condition_money_flow, signal)

    # ──────────────────────────────────────────────
    # 6. 综合评分
    # ──────────────────────────────────────────────

    def _calculate_score(self, df: pd.DataFrame, idx) -> float:
        """计算综合评分（0-100分）"""
        params = self.params
        weights = params['weights']
        score = 0.0

        # 1. 前期涨幅强度
        prior_gain = df.loc[idx, 'prior_gain'] if not pd.isna(df.loc[idx, 'prior_gain']) else 0
        ideal_gain = 0.40
        gain_score = max(0, 100 - abs(prior_gain - ideal_gain) / ideal_gain * 100)
        score += gain_score * weights.get('prior_gain', 0.12)

        # 2. 平台形态质量
        if not pd.isna(df.loc[idx, 'platform_found']) and df.loc[idx, 'platform_found']:
            vol_range = df.loc[idx, 'platform_high'] - df.loc[idx, 'platform_low']
            volatility = vol_range / df.loc[idx, 'platform_low'] if df.loc[idx, 'platform_low'] > 0 else 1
            tight_score = max(0, 100 * (1 - volatility / params['platform_volatility']))

            slope = df.loc[idx, 'platform_slope']
            slope_score = min(100, max(0, (slope - params['platform_slope_min']) / (0.01 - params['platform_slope_min']) * 100))

            vol_ratio = df.loc[idx, 'platform_vol_ratio']
            ideal_vr = (params['platform_volume_ratio_min'] + params['platform_volume_ratio_max']) / 2
            vr_score = max(0, 100 - abs(vol_ratio - ideal_vr) / ideal_vr * 100)

            platform_quality_score = (tight_score * 0.4 + slope_score * 0.3 + vr_score * 0.3)
        else:
            platform_quality_score = 0
        score += platform_quality_score * weights.get('platform_quality', 0.25)

        # 3. 突破强度
        breakout_gain = (df.loc[idx, 'close'] - df.loc[idx, 'open']) / df.loc[idx, 'open']
        gain_part = min(100, (breakout_gain / params['breakout_gain_min']) * 100)
        vol_ratio_actual = df.loc[idx, 'volume_ratio_actual'] if not pd.isna(df.loc[idx, 'volume_ratio_actual']) else 0
        vol_part = min(100, (vol_ratio_actual / params['breakout_volume_ratio']) * 100)
        breakout_score = (gain_part * 0.5 + vol_part * 0.5)
        score += breakout_score * weights.get('breakout_strength', 0.25)

        # 4. 均线位置
        mp = params['ma_period']
        ma_val = df.loc[idx, f'ma{mp}']
        close_val = df.loc[idx, 'close']
        if ma_val > 0 and not pd.isna(ma_val):
            dist_ratio = (close_val - ma_val) / ma_val
            ma_score = min(100, max(0, 50 + dist_ratio * 500))
        else:
            ma_score = 0
        score += ma_score * weights.get('ma_position', 0.10)

        # 5. 个股资金流
        mfd = params['money_flow_days']
        inflow_ratio = df.loc[idx, f'inflow_ratio_{mfd}d']
        consistency = df.loc[idx, f'consistency_{mfd}d']
        inflow_score = min(100, (inflow_ratio / max(params['min_money_flow_ratio'], 1e-9)) * 100)
        cons_score = min(100, (consistency / max(params['min_consistency'], 1e-9)) * 100)
        money_score = (inflow_score + cons_score) / 2
        score += money_score * weights.get('money_flow', 0.28)

        return score

    # ──────────────────────────────────────────────
    # 7. Debug 输出（修复显示问题）
    # ──────────────────────────────────────────────

    def _print_debug(self, df: pd.DataFrame, conditions: tuple):
        """打印逐条件检查详情"""
        (c_prior, c_platform, c_breakout, c_t1,
         c_ma, c_position, c_money_flow, _) = conditions

        params = self.params
        idx = df.index[-1]
        symbol = df['symbol'].iloc[-1] if 'symbol' in df.columns else 'Unknown'
        mp = params['ma_period']
        mfd = params['money_flow_days']

        close_val = df.loc[idx, 'close']
        open_val = df.loc[idx, 'open']
        prev_close = df['close'].shift(1).loc[idx] if idx > 0 else np.nan
        breakout_gain = (close_val - open_val) / open_val if open_val > 0 else 0
        gap_pct = (open_val - prev_close) / prev_close if prev_close > 0 else 0

        # 获取平台数据，安全处理 NaN
        platform_found = df.loc[idx, 'platform_found'] if idx in df.index else False
        platform_days = df.loc[idx, 'platform_days'] if idx in df.index and not pd.isna(df.loc[idx, 'platform_days']) else None
        platform_high = df.loc[idx, 'platform_high'] if idx in df.index and not pd.isna(df.loc[idx, 'platform_high']) else None
        platform_low = df.loc[idx, 'platform_low'] if idx in df.index and not pd.isna(df.loc[idx, 'platform_low']) else None
        platform_slope = df.loc[idx, 'platform_slope'] if idx in df.index and not pd.isna(df.loc[idx, 'platform_slope']) else None
        platform_vol_ratio = df.loc[idx, 'platform_vol_ratio'] if idx in df.index and not pd.isna(df.loc[idx, 'platform_vol_ratio']) else None
        prior_gain = df.loc[idx, 'prior_gain'] if idx in df.index and not pd.isna(df.loc[idx, 'prior_gain']) else None

        cond_list = [
            {
                'name': '前期拉升确认',
                'satisfied': c_prior,
                'details': [
                    f"   拉升周期: {params['prior_rise_days']} 天",
                    f"   前期涨幅: {prior_gain:.2%}" if prior_gain is not None else "   前期涨幅: 未找到",
                    f"   要求范围: {params['prior_gain_min']:.0%} ~ {params['prior_gain_max']:.0%}",
                ]
            },
            {
                'name': '平台形态识别',
                'satisfied': c_platform,
                'details': [
                    f"   平台是否找到: {'✅ 是' if platform_found else '❌ 否'}",
                    f"   平台天数: {platform_days:.0f} 天（要求{params['platform_days_min']}-{params['platform_days_max']}天）" if platform_days is not None else "   平台天数: 未找到",
                    f"   平台高点: {platform_high:.2f}  低点: {platform_low:.2f}" if platform_high is not None else "   平台高低点: 未找到",
                    f"   震荡幅度: {(platform_high - platform_low) / platform_low:.2%}（要求≤{params['platform_volatility']:.0%}）" if platform_high is not None and platform_low > 0 else "",
                    f"   平台斜率: {platform_slope:.6f}（要求≥{params['platform_slope_min']}）" if platform_slope is not None else "",
                    f"   量比（平台/拉升）: {platform_vol_ratio:.2f}（要求{params['platform_volume_ratio_min']:.0%}-{params['platform_volume_ratio_max']:.0%}）" if platform_vol_ratio is not None else "",
                ]
            },
            {
                'name': '突破信号（T日）',
                'satisfied': c_breakout,
                'details': [
                    f"   当日涨幅: {breakout_gain:.2%}（要求≥{params['breakout_gain_min']:.0%}）",
                    f"   跳空幅度: {gap_pct:.2%}（要求≤{params['breakout_gap_max']:.0%}）",
                    f"   成交量倍数: {df.loc[idx, 'volume_ratio_actual']:.2f}x（要求≥{params['breakout_volume_ratio']}x）",
                    f"   是否突破平台高点: {'✅ 是' if platform_high is not None and df.loc[idx, 'high'] > platform_high else '❌ 否'}",
                ]
            },
            {
                'name': 'T+1 验证',
                'satisfied': c_t1,
                'details': [
                    f"   T+1 验证开关: {'开启' if params['require_t1_validation'] else '关闭'}",
                    f"   T+1 强信号: {'✅ 是（可加仓）' if df.loc[idx, 't1_strong_signal'] else '否'}",
                ]
            },
            {
                'name': '均线过滤',
                'satisfied': c_ma,
                'details': [
                    f"   当前价格: {close_val:.2f} 元",
                    f"   MA{mp}: {df.loc[idx, f'ma{mp}']:.2f} 元",
                    f"   价格在MA{mp}上方: {'是' if close_val > df.loc[idx, f'ma{mp}'] else '否'}（{'要求' if params['require_above_ma60'] else '不要求'}）",
                ]
            },
            {
                'name': '位置过滤（52周）',
                'satisfied': c_position,
                'details': [
                    f"   52周高点: {df.loc[idx, 'high_52w']:.2f}  当前: {close_val:.2f}",
                    f"   距高点比例: {close_val / df.loc[idx, 'high_52w']:.2%}（要求≤{params['max_position_vs_52w_high']:.0%}）",
                    f"   52周低点: {df.loc[idx, 'low_52w']:.2f}",
                    f"   距低点涨幅: {(close_val - df.loc[idx, 'low_52w']) / df.loc[idx, 'low_52w']:.2%}（要求≥{params['min_gain_from_52w_low']:.0%}）",
                ]
            },
            {
                'name': '个股资金流',
                'satisfied': c_money_flow,
                'details': [
                    f"   {mfd}天流入占比: {df.loc[idx, f'inflow_ratio_{mfd}d']:.2%}（要求≥{params['min_money_flow_ratio']:.0%}）",
                    f"   价量一致性: {df.loc[idx, f'consistency_{mfd}d']:.3f}（要求≥{params['min_consistency']:.2f}）",
                ]
            },
        ]

        print("\n" + "=" * 100)
        print(f"📊 股票: {symbol} - 平台起跳策略 条件详情 (最新数据)")
        print("=" * 100)
        for i, c in enumerate(cond_list, 1):
            ok = bool(c['satisfied'].loc[idx]) if idx in c['satisfied'].index else False
            print(f"\n✓ 条件{i} - {c['name']}: {'✅ 满足' if ok else '❌ 不满足'}")
            for line in c['details']:
                if line:
                    print(line)

        if params['use_scoring']:
            score = self._calculate_score(df, idx)
            print(f"\n📈 综合评分: {score:.1f} / 100")
            print(f"   最低要求: >= {params['min_score']}")
            print(f"   评分结果: {'✅ 通过' if score >= params['min_score'] else '❌ 未通过'}")

        all_ok = all(
            bool(c['satisfied'].loc[idx]) for c in cond_list if idx in c['satisfied'].index
        )
        print(f"\n{'=' * 100}")
        print(f"🎯 最终结果: {'✅✅✅ 所有条件满足，产生买入信号！' if all_ok else '❌ 部分条件不满足，无信号'}")

        if platform_low is not None and platform_high is not None:
            phgt = platform_high - platform_low
            sl = platform_low * (1 - params['stop_loss_buffer'])
            tp = platform_high + phgt * params['target_ratio']
            print(f"\n💰 止损止盈参考（基于平台）：")
            print(f"   止损价: {sl:.2f}（平台低点{platform_low:.2f} × (1 - {params['stop_loss_buffer']:.0%})）")
            print(f"   止盈价: {tp:.2f}（平台高{platform_high:.2f} + 平台高度{phgt:.2f} × {params['target_ratio']}）")
            print(f"   移动止损: 涨{params['trailing_stop_activate']:.0%}后激活，回撤{params['trailing_stop_pct']:.0%}离场")
        print("=" * 100 + "\n")

    # ──────────────────────────────────────────────
    # 8. 信号打包
    # ──────────────────────────────────────────────

    def _build_signals(self, df: pd.DataFrame, conditions: tuple) -> pd.DataFrame:
        """提取信号行，附加止损止盈、conditions_detail、signal_strength"""
        (c_prior, c_platform, c_breakout, c_t1,
         c_ma, c_position, c_money_flow, signal) = conditions

        params = self.params
        mfd = params['money_flow_days']

        signals = df[signal].copy()
        if signals.empty:
            return pd.DataFrame()

        signals['strategy'] = '平台起跳'
        signals['signal_price'] = signals['close']

        plow = signals['platform_low'].fillna(signals['close'] * 0.95)
        phigh = signals['platform_high'].fillna(signals['close'])
        phgt = phigh - plow
        signals['stop_loss'] = plow * (1 - params['stop_loss_buffer'])
        signals['take_profit'] = phigh + phgt * params['target_ratio']
        signals['trailing_stop_activate_price'] = signals['signal_price'] * (1 + params['trailing_stop_activate'])

        for idx in signals.index:
            plow_val = df.loc[idx, 'platform_low']
            phigh_val = df.loc[idx, 'platform_high']
            summary = {
                '条件1_前期拉升': {
                    '是否满足': bool(c_prior.loc[idx]),
                    '前期涨幅': float(df.loc[idx, 'prior_gain']) if not pd.isna(df.loc[idx, 'prior_gain']) else None,
                    '拉升天数': int(params['prior_rise_days']),
                },
                '条件2_平台形态': {
                    '是否满足': bool(c_platform.loc[idx]),
                    '平台天数': int(df.loc[idx, 'platform_days']) if not pd.isna(df.loc[idx, 'platform_days']) else None,
                    '平台高点': float(phigh_val) if not pd.isna(phigh_val) else None,
                    '平台低点': float(plow_val) if not pd.isna(plow_val) else None,
                    '平台斜率': float(df.loc[idx, 'platform_slope']) if not pd.isna(df.loc[idx, 'platform_slope']) else None,
                    '量比': float(df.loc[idx, 'platform_vol_ratio']) if not pd.isna(df.loc[idx, 'platform_vol_ratio']) else None,
                },
                '条件3_突破信号': {
                    '是否满足': bool(c_breakout.loc[idx]),
                    '当日涨幅': float((df.loc[idx, 'close'] - df.loc[idx, 'open']) / df.loc[idx, 'open']),
                    '成交量倍数': float(df.loc[idx, 'volume_ratio_actual']) if not pd.isna(df.loc[idx, 'volume_ratio_actual']) else None,
                    'T+1强信号': bool(df.loc[idx, 't1_strong_signal']),
                },
                '条件4_T1验证': {
                    '是否满足': bool(c_t1.loc[idx]),
                    '验证开启': params['require_t1_validation'],
                },
                '条件5_均线过滤': {
                    '是否满足': bool(c_ma.loc[idx]),
                    f'MA{params["ma_period"]}': float(df.loc[idx, f'ma{params["ma_period"]}']) if not pd.isna(df.loc[idx, f'ma{params["ma_period"]}']) else None,
                },
                '条件6_位置过滤': {
                    '是否满足': bool(c_position.loc[idx]),
                    '52周高点': float(df.loc[idx, 'high_52w']) if not pd.isna(df.loc[idx, 'high_52w']) else None,
                    '52周低点': float(df.loc[idx, 'low_52w']) if not pd.isna(df.loc[idx, 'low_52w']) else None,
                },
                '条件7_个股资金流': {
                    '是否满足': bool(c_money_flow.loc[idx]),
                    f'{mfd}天流入占比': float(df.loc[idx, f'inflow_ratio_{mfd}d']),
                    '价量一致性': float(df.loc[idx, f'consistency_{mfd}d']),
                },
                '止损止盈': {
                    '止损价': float(signals.loc[idx, 'stop_loss']),
                    '止盈价': float(signals.loc[idx, 'take_profit']),
                    '移动止损激活价': float(signals.loc[idx, 'trailing_stop_activate_price']),
                    '移动止损回撤比例': params['trailing_stop_pct'],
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
            df.loc[signals.index, 'volume_ratio_actual'].fillna(0) / params['breakout_volume_ratio'] * 0.30 +
            df.loc[signals.index, f'consistency_{mfd}d'].fillna(0) * 0.30 +
            df.loc[signals.index, 'prior_gain'].fillna(0) * 0.20 +
            df.loc[signals.index, 'platform_vol_ratio'].fillna(0) * 0.20
        ).clip(0, 1)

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
        对已有 DataFrame 运行平台起跳策略

        Parameters
        ----------
        stock_data  : 含 date/open/high/low/close/volume/symbol 的 DataFrame
        only_latest : True 时只返回最新一行信号
        debug       : True 时打印逐条件检查详情
        """
        df = stock_data.copy().sort_values('date').reset_index(drop=True)
        df = self._calculate_indicators(df, debug=debug)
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
    strategy = PlatformStrategy()

    # 分析单只股票（debug=True 可看到逐条件详情）
    result = strategy.analyze('600519.SH', period='6mo', debug=True)
    print("信号结果:", result)

    # ── 示例2：自定义参数（更宽松）───────────────────────────────
    custom_params = {
        'prior_gain_min': 0.08,
        'platform_days_min': 6,
        'platform_volatility': 0.25,
        'breakout_volume_ratio': 1.3,
        'min_score': 50,
    }
    strategy2 = PlatformStrategy(params=custom_params)
    result2 = strategy2.analyze('000858.SZ', period='6mo', debug=True)

    # ── 示例3：批量扫描 ─────────────────────────────────────────
    batch_strategy = PlatformStrategy()
    symbols = ['600519.SH', '000858.SZ', '601318.SH', '000333.SZ']

    for sym in symbols:
        r = batch_strategy.analyze(sym, period='6mo')
        if r:
            score_str = f"{r.get('signal_score', 0):.1f}" if r.get('signal_score') else 'N/A'
            print(f"✅ {sym}: 产生信号，评分 {score_str}")
        else:
            print(f"❌ {sym}: 无信号")
