#!/usr/bin/env python3
"""
股票信号保存器 v2
运行选股策略并将结果保存为标准列表格式，供 verify_returns.py 每日跟踪使用

使用方法:
    python save_signals.py --pool us_tech --strategy all --max-stocks 20
    python save_signals.py --pool a_stock_top100 --strategy reversal --max-stocks 50
"""

import json
import os
import sys
import argparse
import pandas as pd
from datetime import datetime

# 确保无论从哪个目录运行，都能找到同目录下的 stock_scanner.py
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from stock_scanner import StockScanner
    print("✅ 已从 stock_scanner.py 导入 StockScanner")
except ImportError as e:
    print(f"⚠️  导入 StockScanner 失败: {e}")
    sys.exit(1)

SIGNALS_DIR = "signal_lists"


def save_signal_list(results_df, pool_name: str, strategy: str) -> str:
    """
    将扫描结果保存为标准信号列表文件。

    每条信号初始字段说明：
      entry_price       买入价（信号当天收盘价），verify_returns.py 首次运行时会用
                        实际获取到的收盘价覆盖（以防信号价和实际收盘有差异）
      stop_loss         止损价
      take_profit       止盈价
      signal_strength   信号强度

      daily_track       每日盈亏记录列表，由 verify_returns.py 每天追加，初始为空
      latest_price      最新收盘价，每次运行后更新
      latest_pnl        最新累计盈亏 %，每次运行后更新
      latest_trading_day 当前第几个交易日
      latest_date       最新数据日期
      completed         是否已满7个交易日
      verdict           最终裁决，completed=True 后写入
      last_update       最近一次 verify_returns.py 运行日期
    """
    os.makedirs(SIGNALS_DIR, exist_ok=True)

    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    scan_date = datetime.now().strftime('%Y-%m-%d')
    scan_id   = f"{pool_name}_{strategy}_{timestamp}"

    signal_records = []
    for _, row in results_df.iterrows():
        # 解析 conditions_detail：扫描器存的是 JSON 字符串，转回 dict 存储
        raw_detail = row.get("conditions_detail", None)
        if isinstance(raw_detail, str):
            try:
                conditions_detail = json.loads(raw_detail)
            except (json.JSONDecodeError, ValueError):
                conditions_detail = {"raw": raw_detail}
        elif isinstance(raw_detail, dict):
            conditions_detail = raw_detail
        else:
            conditions_detail = {}

        record = {
            # ── 核心标识 ──
            "scan_id":          scan_id,
            "scan_date":        scan_date,
            "scan_timestamp":   timestamp,

            # ── 股票信息 ──
            "symbol":           row.get("symbol", ""),
            "stock_name":       row.get("stock_name", ""),
            "industry":         row.get("industry", ""),
            "market":           row.get("market", ""),
            "area":             row.get("area", ""),
            "total_mv_yi":      row.get("total_mv_yi"),
            "circ_mv_yi":       row.get("circ_mv_yi"),
            "pe_ttm":           row.get("pe_ttm"),
            "pb":               row.get("pb"),
            "strategy":         row.get("strategy", ""),

            # ── 入场信息 ──
            "entry_price":      float(row.get("signal_price", 0)),
            "scan_price":       float(row.get("latest_price", 0) or 0),  # 扫描时最新价
            "stop_loss":        float(row.get("stop_loss", 0)),
            "take_profit":      float(row.get("take_profit", 0)),
            "signal_strength":  float(row.get("signal_strength", 0)),

            # ── 满足条件详情（扫描时快照） ──
            "conditions_detail": conditions_detail,

            # ── 每日跟踪（由 verify_returns.py 填充） ──
            "daily_track":      [],     # 每个交易日追加一条记录
            "latest_price":     None,   # 最新收盘价
            "latest_pnl":       None,   # 最新累计盈亏 %
            "latest_trading_day": 0,    # 当前第几个交易日
            "latest_date":      None,   # 最新数据日期
            "completed":        False,  # 是否满7个交易日
            "verdict":          None,   # 最终裁决
            "last_update":      None,   # 最近一次更新日期

            # ── 文件级状态（供 manifest 快速判断） ──
            "verified":         False,  # 是否跑过 verify_returns.py
        }
        signal_records.append(record)

    # ── 保存 JSON ──
    json_path = os.path.join(SIGNALS_DIR, f"{scan_id}.json")
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump({
            "meta": {
                "scan_id":       scan_id,
                "scan_date":     scan_date,
                "pool":          pool_name,
                "strategy":      strategy,
                "total_signals": len(signal_records),
                "verified":      False,
                "fully_verified": False,
                "completed_count": 0,
                "tracking_count":  len(signal_records),
                "win_count":      0,
                "loss_count":     0,
                "win_rate":       0,
                "last_update":    None,
            },
            "signals": signal_records
        }, f, ensure_ascii=False, indent=2)

    # ── 更新清单 ──
    manifest_path = os.path.join(SIGNALS_DIR, "manifest.json")
    if os.path.exists(manifest_path):
        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)
    else:
        manifest = {"scans": []}

    manifest["scans"].append({
        "scan_id":         scan_id,
        "scan_date":       scan_date,
        "pool":            pool_name,
        "strategy":        strategy,
        "total_signals":   len(signal_records),
        "verified":        False,
        "fully_verified":  False,
        "completed_count": 0,
        "tracking_count":  len(signal_records),
        "win_rate":        None,
        "last_update":     None,
        "json_file":       os.path.basename(json_path),
    })

    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    print(f"\n{'='*60}")
    print(f"✅ 信号列表已保存!")
    print(f"   扫描ID  : {scan_id}")
    print(f"   信号数  : {len(signal_records)} 只股票")
    print(f"   JSON    : {json_path}")
    print(f"   清单    : {manifest_path}")
    print(f"{'='*60}")
    print(f"\n💡 运行以下命令开始每日跟踪:")
    print(f"   python verify_returns.py --scan-id {scan_id}\n")

    return json_path


def main():
    parser = argparse.ArgumentParser(description="股票信号扫描 + 保存 v2")
    parser.add_argument("--pool",       type=str, default="a_stock_top100", help="股票池 (a_stock_top100 / hk_stock_top50 / us_tech)")
    parser.add_argument("--strategy",   type=str, default="all",
                        help="策略 (reversal/breakout/pullback/platform/all)")
    parser.add_argument("--max-stocks", type=int, default=1000)
    parser.add_argument("--period",     type=str, default="6mo")
    parser.add_argument("--delay",      type=float, default=0.3)
    parser.add_argument("--debug",      action="store_true", default=False)

    args = parser.parse_args()

    scanner    = StockScanner()
    pools      = args.pool.split(",")
    strategies = [args.strategy] if args.strategy != "all" else ["all"]

    print(f"\n🚀 开始扫描...")
    results = scanner.scan(
        pool_names=pools,
        strategies=strategies,
        period=args.period,
        max_stocks=args.max_stocks,
        delay=args.delay,
        debug=args.debug
    )

    if results.empty:
        print("❌ 未发现符合条件的股票，无需保存")
        return

    print(f"\n📊 发现 {len(results)} 个信号，开始保存...")
    save_signal_list(results, args.pool, args.strategy)

    preview_cols = ["symbol", "strategy", "signal_price",
                    "stop_loss", "take_profit", "signal_strength"]
    available = [c for c in preview_cols if c in results.columns]
    print("📋 信号预览:")
    print(results[available].to_string(index=False))


if __name__ == "__main__":
    main()
