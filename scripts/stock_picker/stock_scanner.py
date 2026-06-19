#!/usr/bin/env python3
"""
股票智能选股扫描器
支持三种策略：强势突破（breakout）、平台起跳（platform）、V型反转（reversal）
"""

import pandas as pd
from datetime import datetime, timedelta
import warnings
import time
import json
import argparse
import os
import reveral_scanner
import breakout_scanner
import platform_scanner
import tushare as ts

warnings.filterwarnings('ignore')

ts.set_token('474912a1549b5d7e04acd729ba06cb5880a9e3624e1eaea0f301ecee')
_pro = ts.pro_api()

_PERIOD_DAYS = {
    '1mo': 30, '3mo': 90, '6mo': 180,
    '1y': 365, '2y': 730, '5y': 1825,
}


class StockScanner:
    """股票扫描器 - 调用强势突破、平台起跳、V型反转三种策略"""

    def __init__(self):
        self._breakout = breakout_scanner.BreakoutStrategy()
        self._platform = platform_scanner.PlatformStrategy()
        self._reversal = reveral_scanner.ReversalStrategy(verbose=False)

        self.stock_symbols, self.stock_info_map = self._load_a_stock_pool()

    def _load_a_stock_pool(self):
        """从 a_stock_list_basic.json 加载股票池和股票信息映射表"""
        json_path = os.path.join(os.path.dirname(__file__), 'a_stock_list_basic.json')
        if not os.path.exists(json_path):
            print(f"⚠️  未找到 {json_path}，请确保文件存在")
            return [], {}

        with open(json_path, 'r', encoding='utf-8') as f:
            stocks = json.load(f)

        exchange_suffix = {'SSE': '.SS', 'SZSE': '.SZ'}
        symbols = []
        info_map = {}
        for s in stocks:
            if s.get('status', {}).get('is_st'):
                continue
            code = s.get('stock_code', '')
            suffix = exchange_suffix.get(s.get('exchange', ''), '')
            if not code or not suffix:
                continue
            symbol = f"{code}{suffix}"
            symbols.append(symbol)
            md = s.get('market_data') or {}
            info_map[symbol] = {
                'stock_name':  s.get('stock_name', ''),
                'industry':    s.get('industry', ''),
                'market':      s.get('market', ''),
                'area':        s.get('area', ''),
                'total_mv_yi': md.get('total_mv_yi'),
                'circ_mv_yi':  md.get('circ_mv_yi'),
                'pe_ttm':      md.get('pe_ttm'),
                'pb':          md.get('pb'),
            }

        print(f"✅ 从 a_stock_list_basic.json 加载 {len(symbols)} 只股票")
        return symbols, info_map

    def fetch_stock_data(self, symbol: str, period: str = '6mo'):
        """拉取股票日线数据（tushare 前复权）"""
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

    def _enrich_signal(self, signal: dict, symbol: str, df: pd.DataFrame) -> dict:
        """
        为信号填充所有必需字段
        确保输出字段完整，缺失值用默认值填充
        """
        # 策略名称映射（如果信号中没有 strategy 字段）
        strategy_name = signal.get('strategy', 'unknown')

        # 获取股票基本信息
        info = self.stock_info_map.get(symbol, {})

        # 构建完整信号字典
        enriched = {
            # 股票基础信息
            'symbol': symbol,
            'stock_name': info.get('stock_name', ''),
            'industry': info.get('industry', ''),
            'market': info.get('market', ''),
            'area': info.get('area', ''),
            'total_mv_yi': info.get('total_mv_yi'),
            'circ_mv_yi': info.get('circ_mv_yi'),
            'pe_ttm': info.get('pe_ttm'),
            'pb': info.get('pb'),

            # 策略信息
            'strategy': strategy_name,
            'signal_date': signal.get('signal_date', df['date'].iloc[-1].strftime('%Y-%m-%d')),
            'signal_price': signal.get('signal_price', signal.get('latest_price', df['close'].iloc[-1])),
            'latest_price': df['close'].iloc[-1],

            # 止损止盈
            'stop_loss': signal.get('stop_loss'),
            'take_profit': signal.get('take_profit'),

            # 评分
            'signal_strength': signal.get('signal_strength'),
            'signal_score': signal.get('signal_score'),

            # 条件详情（JSON格式，用于调试）
            'conditions_detail': signal.get('conditions_detail'),
        }

        # 确保数值字段不为 None（用默认值填充）
        numeric_defaults = {
            'total_mv_yi': 0.0,
            'circ_mv_yi': 0.0,
            'pe_ttm': 0.0,
            'pb': 0.0,
            'signal_price': enriched['latest_price'],
            'stop_loss': 0.0,
            'take_profit': 0.0,
            'signal_strength': 0,
            'signal_score': 0,
        }

        for field, default in numeric_defaults.items():
            if enriched.get(field) is None:
                enriched[field] = default

        return enriched

    def analyze_stock(self, symbol: str, period: str = '6mo',
                      strategies: list = None, only_latest: bool = True,
                      debug: bool = False):
        """
        分析单只股票，返回所有策略的信号列表（每个策略最多返回1个信号）
        不再按评分排序取最高分，而是全部保留
        """
        df = self.fetch_stock_data(symbol, period)
        if df is None:
            return []

        strategy_map = {
            'breakout': ('强势突破', self._breakout),
            'platform': ('平台起跳', self._platform),
            'reversal': ('V型反转', self._reversal),
        }

        # 确定要运行的策略
        if not strategies or strategies == ['all']:
            targets = list(strategy_map.values())
        else:
            targets = [strategy_map[k] for k in strategies if k in strategy_map]

        all_signals = []
        for strategy_name, strategy_instance in targets:
            signals = strategy_instance.find_signals(df, only_latest=only_latest, debug=debug)
            if signals is not None and len(signals) > 0:
                # 每个策略只取最优的一个信号
                signal = signals.iloc[0].to_dict()
                signal['strategy'] = strategy_name
                # 确保信号有基本字段
                if 'signal_date' not in signal:
                    signal['signal_date'] = df['date'].iloc[-1].strftime('%Y-%m-%d')
                if 'signal_price' not in signal:
                    signal['signal_price'] = signal.get('latest_price', df['close'].iloc[-1])
                if 'latest_price' not in signal:
                    signal['latest_price'] = df['close'].iloc[-1]

                # 填充完整字段
                enriched_signal = self._enrich_signal(signal, symbol, df)
                all_signals.append(enriched_signal)

        return all_signals

    def scan(self, strategies=None, period='6mo',
             max_stocks=None, delay=0.5, debug=False):
        """
        扫描股票池，返回所有信号 DataFrame
        每个策略的信号都会保留，用 strategy 列区分来源
        """
        all_symbols = self.stock_symbols
        if not all_symbols:
            print("❌ 股票池为空，请检查 a_stock_list_basic.json 文件")
            return pd.DataFrame()

        if max_stocks:
            all_symbols = all_symbols[:max_stocks]

        strat_names = strategies or ['all']
        print("\n" + "="*80)
        print(f"开始扫描 - 共 {len(all_symbols)} 只股票".center(76))
        print(f"策略: {', '.join(strat_names)}".center(76))
        print(f"Debug模式: {'开启' if debug else '关闭'}".center(76))
        print("="*80 + "\n")

        # 重置大盘资金流缓存
        self._breakout.reset_market_flow_cache()
        self._platform.reset_market_flow_cache()

        all_results = []
        start_time = time.time()

        for i, symbol in enumerate(all_symbols, 1):
            print(f"[{i}/{len(all_symbols)}] {symbol}", end='')

            signals = self.analyze_stock(symbol, period, strat_names,
                                         only_latest=True, debug=debug)
            if signals:
                all_results.extend(signals)
                strategies_found = ', '.join(set([s['strategy'] for s in signals]))
                print(f" ✓ 发现 {len(signals)} 个信号: {strategies_found}")
            else:
                print(" -")

            if delay > 0 and i < len(all_symbols):
                time.sleep(delay)

        elapsed = time.time() - start_time
        print("\n" + "="*80)
        print(f"扫描完成! 耗时: {elapsed:.1f}秒".center(76))
        print(f"发现 {len(all_results)} 个信号".center(76))
        if all_results:
            unique_symbols = len(set(r['symbol'] for r in all_results))
            print(f"涉及 {unique_symbols} 只股票".center(76))
        print("="*80 + "\n")

        if not all_results:
            return pd.DataFrame()

        df_out = pd.DataFrame(all_results)

        # 整理列顺序
        key_cols = [
            'symbol', 'stock_name', 'industry', 'market', 'area',
            'total_mv_yi', 'circ_mv_yi', 'pe_ttm', 'pb',
            'strategy', 'signal_date', 'signal_price', 'latest_price',
            'stop_loss', 'take_profit', 'signal_strength', 'signal_score',
            'conditions_detail',
        ]
        available_cols = [c for c in key_cols if c in df_out.columns]
        df_out = df_out[available_cols]

        # 数值列保留4位小数
        skip_round = {'symbol', 'stock_name', 'industry', 'market',
                      'area', 'signal_date', 'strategy', 'conditions_detail'}
        numeric_cols = [c for c in df_out.columns if c not in skip_round]
        df_out[numeric_cols] = df_out[numeric_cols].round(4)

        # 按策略和评分排序
        if 'signal_score' in df_out.columns:
            df_out = df_out.sort_values(['strategy', 'signal_score'], ascending=[True, False])
        elif 'signal_strength' in df_out.columns:
            df_out = df_out.sort_values(['strategy', 'signal_strength'], ascending=[True, False])

        return df_out


def main():
    parser = argparse.ArgumentParser(description='股票智能选股扫描器')
    parser.add_argument('--strategy', type=str, default='all',
                        help='策略名称 (reversal/breakout/platform/all)')
    parser.add_argument('--max-stocks', type=int, default=None,
                        help='最多扫描股票数量（默认全部）')
    parser.add_argument('--period', type=str, default='6mo',
                        help='数据周期 (3mo/6mo/1y)')
    parser.add_argument('--debug', action='store_true',
                        help='开启调试模式，打印详细条件检查信息')
    parser.add_argument('--delay', type=float, default=0,
                        help='扫描间隔时间(秒)，默认0秒')

    args = parser.parse_args()

    scanner = StockScanner()
    strategies = [args.strategy] if args.strategy != 'all' else ['all']

    results = scanner.scan(
        strategies=strategies,
        period=args.period,
        max_stocks=args.max_stocks,
        delay=args.delay,
        debug=args.debug,
    )

    if results.empty:
        print("❌ 未发现符合条件的股票")
        return

    # 输出到当前目录下的 stock_scan_results 目录
    current_dir = os.getcwd()
    output_dir = os.path.join(current_dir, 'stock_scan_results')
    os.makedirs(output_dir, exist_ok=True)

    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    strategy_name = args.strategy
    filename_csv = f"scan_results_{strategy_name}_{timestamp}.csv"
    filename_json = f"scan_results_{strategy_name}_{timestamp}.json"
    output_path_csv = os.path.join(output_dir, filename_csv)
    output_path_json = os.path.join(output_dir, filename_json)

    results.to_csv(output_path_csv, index=False, encoding='utf-8-sig')
    results.to_json(output_path_json, orient='records', force_ascii=False, indent=2)

    print(f"\n📁 CSV 结果已保存: {output_path_csv}")
    print(f"📁 JSON 结果已保存: {output_path_json}")

    # 按策略统计
    print("\n" + "="*80)
    print("📊 扫描结果摘要")
    print("="*80)
    strategy_counts = results['strategy'].value_counts()
    for strat, count in strategy_counts.items():
        print(f"  {strat}: {count} 个信号")
    print(f"  合计: {len(results)} 个信号 (涉及 {results['symbol'].nunique()} 只股票)")

    # 显示前10行
    print("\n" + "="*80)
    print("📋 前10条信号")
    print("="*80)
    display_cols = ['symbol', 'stock_name', 'strategy', 'signal_price', 'signal_score']
    display_cols = [c for c in display_cols if c in results.columns]
    print(results[display_cols].head(10).to_string())


if __name__ == "__main__":
    main()
