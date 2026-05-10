#!/usr/bin/env python3
"""
股票信号每日盈亏跟踪器 v3

设计思路：
  每次运行都获取最新价格，实时更新每个持仓日的盈亏。
  不需要等7天，每天跑一次就能看当天盈亏。

信号 JSON 数据结构（每条信号新增字段）：
  entry_price         买入价（信号当天收盘价）
  daily_track: [      每个交易日一条记录，每次运行自动追加/更新
    {
      date            日期 '2026-04-28'
      trading_day     第几个交易日（1, 2, 3 ...）
      close           当天收盘价
      pnl             相对买入价的累计盈亏 % (0.032 = +3.2%)
      hit_stop        当天是否触及止损（用最低价判断）
      hit_tp          当天是否触及止盈（用最高价判断）
    }
  ]
  latest_price        最新收盘价
  latest_pnl          最新盈亏 %
  latest_trading_day  当前第几个交易日
  completed           是否已满 7 个交易日
  verdict             最终裁决（completed=True 后写入）

使用方法：
  python verify_returns.py                    # 更新最新一次扫描
  python verify_returns.py --all              # 更新所有未完成的
  python verify_returns.py --scan-id xxx      # 更新指定扫描
  python verify_returns.py --report           # 生成汇总报告
  python verify_returns.py --report --all     # 汇总所有（含未完成）
"""

import json
import os
import argparse
import time
from datetime import datetime, timedelta
from typing import Optional, List, Dict

import pandas as pd
import tushare as ts

ts.set_token('474912a1549b5d7e04acd729ba06cb5880a9e3624e1eaea0f301ecee')
_pro = ts.pro_api()

SIGNALS_DIR = "signal_lists"
REPORTS_DIR = "verify_reports"
TRACK_DAYS  = 7    # 跟踪的交易日天数
MAX_HOLIDAY = 5    # 节假日容忍：最多允许连续缺失的交易日数


def _fmt_timestamp(ts: str) -> str:
    """将 '20260509_163640' 格式化为 '2026-05-09 16:36:40'"""
    try:
        return datetime.strptime(ts, "%Y%m%d_%H%M%S").strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return ts


# ============================================================
# 价格获取
# ============================================================

def fetch_ohlcv(symbol: str, signal_date_str: str) -> Optional[pd.DataFrame]:
    """
    获取从信号日（含当天）到今天的 OHLCV 日线数据（tushare 前复权）。

    返回: DataFrame，index 为 date，含 Open/High/Low/Close/Volume（首字母大写）
          失败返回 None
    """
    try:
        # Yahoo Finance 格式 → tushare 格式：600519.SS → 600519.SH
        ts_code    = symbol.replace(".SS", ".SH")
        start_date = datetime.strptime(signal_date_str, "%Y-%m-%d").strftime("%Y%m%d")
        end_date   = (datetime.now() + timedelta(days=1)).strftime("%Y%m%d")

        df = _pro.daily(
            ts_code=ts_code,
            start_date=start_date,
            end_date=end_date,
            fields="trade_date,open,high,low,close,vol"
        )

        if df is None or df.empty:
            return None

        df = df.rename(columns={
            "trade_date": "date",
            "open": "Open", "high": "High",
            "low": "Low",   "close": "Close", "vol": "Volume"
        })
        df["date"] = pd.to_datetime(df["date"])
        df = df.set_index("date").sort_index()
        return df

    except Exception as e:
        print(f"    ⚠️  {symbol} 获取数据失败: {e}")
        return None


# ============================================================
# 构建每日跟踪记录
# ============================================================

def build_daily_track(df: pd.DataFrame,
                      entry_price: float,
                      stop_loss: float,
                      take_profit: float) -> List[Dict]:
    """
    把 OHLCV 数据转成每日盈亏跟踪列表。

    规则：
      df.iloc[0]  = 信号当天（买入日），不计入 trading_day
      df.iloc[1]  = 第1个交易日  → trading_day=1
      df.iloc[n]  = 第n个交易日  → trading_day=n
      最多取 TRACK_DAYS 个交易日

    hit_stop / hit_tp 用当天的最低/最高价判断，
    比只用收盘价更贴近实际（盘中触及了也算）。
    """
    track = []

    # iloc[0] 是买入日，从 iloc[1] 开始计算
    trading_rows = df.iloc[1: TRACK_DAYS + 1]

    for trading_day, (date_idx, row) in enumerate(trading_rows.iterrows(), start=1):
        close = float(row["Close"])
        low   = float(row["Low"])
        high  = float(row["High"])

        pnl = round((close - entry_price) / entry_price, 4) if entry_price > 0 else 0.0

        hit_stop = bool(stop_loss  > 0 and low  <= stop_loss)
        hit_tp   = bool(take_profit > 0 and high >= take_profit)

        track.append({
            "date":        date_idx.strftime("%Y-%m-%d"),
            "trading_day": trading_day,
            "close":       round(close, 4),
            "pnl":         pnl,          # 累计盈亏，相对买入价
            "hit_stop":    hit_stop,
            "hit_tp":      hit_tp,
        })

    return track


def decide_verdict(track: List[Dict], completed: bool) -> str:
    """
    根据每日跟踪记录给出裁决。
    只有 completed=True（满7个交易日）才给出最终裁决，否则返回 'tracking'。

    优先级：止损 > 止盈 > 盈亏幅度
    """
    if not completed or not track:
        return "tracking"

    # 任意一天触及止损
    if any(d["hit_stop"] for d in track):
        return "stop_loss"

    # 任意一天触及止盈
    if any(d["hit_tp"] for d in track):
        return "take_profit"

    # 用最后一天收盘价判断
    final_pnl = track[-1]["pnl"]
    if final_pnl >  0.02:
        return "win"
    if final_pnl < -0.02:
        return "loss"
    return "neutral"


def is_completed(track: List[Dict], signal_date_str: str) -> bool:
    """
    判断是否已满 7 个交易日。

    两种情况算完成：
      1. track 里已经有 7 条记录（正常情况）
      2. track 有 >= (7 - MAX_HOLIDAY) 条，且信号发出已超过
         (7 + MAX_HOLIDAY) 个日历天（节假日容错）
    """
    n = len(track)
    if n >= TRACK_DAYS:
        return True

    if n >= TRACK_DAYS - MAX_HOLIDAY and n > 0:
        try:
            signal_date   = datetime.strptime(signal_date_str, "%Y-%m-%d")
            days_elapsed  = (datetime.now() - signal_date).days
            if days_elapsed >= TRACK_DAYS + MAX_HOLIDAY:
                return True  # 节假日容错
        except Exception:
            pass

    return False


# ============================================================
# 单条信号更新
# ============================================================

def update_signal(sig: Dict) -> str:
    """
    更新单条信号的每日盈亏数据。

    返回状态：
      'updated'    → 获取到新数据，已更新
      'completed'  → 刚刚满7个交易日，已写入最终裁决
      'no_change'  → 数据没有变化（今天已经跑过了）
      'no_data'    → 获取不到数据
      'too_new'    → 信号发出不足1天
    """
    symbol      = sig["symbol"]
    scan_date   = sig["scan_date"]
    entry_price = sig["entry_price"]
    stop_loss   = sig.get("stop_loss",   0) or 0
    take_profit = sig.get("take_profit", 0) or 0
    today_str   = datetime.now().strftime("%Y-%m-%d")

    # 已完成且今天没有 --force，跳过
    if sig.get("completed"):
        return "no_change"

    # 信号发出不足1个日历天
    try:
        days_elapsed = (datetime.now() - datetime.strptime(scan_date, "%Y-%m-%d")).days
    except Exception:
        days_elapsed = 0
    if days_elapsed < 1:
        return "too_new"

    # 获取价格数据
    df = fetch_ohlcv(symbol, scan_date)
    if df is None or len(df) == 0:
        return "no_data"

    # 确保信号日的入场价有效（用信号当天收盘价）
    if entry_price <= 0:
        sig["entry_price"] = round(float(df.iloc[0]["Close"]), 4)
        entry_price = sig["entry_price"]

    # 构建完整每日跟踪列表
    new_track = build_daily_track(df, entry_price, stop_loss, take_profit)

    # 检查是否有新数据（对比已有 track 的最后日期）
    old_track     = sig.get("daily_track", [])
    old_last_date = old_track[-1]["date"] if old_track else ""
    new_last_date = new_track[-1]["date"] if new_track else ""

    if new_last_date == old_last_date and old_track:
        # 数据没变化
        return "no_change"

    # 写入 daily_track
    sig["daily_track"] = new_track

    # 更新摘要字段
    if new_track:
        latest = new_track[-1]
        sig["latest_price"]       = latest["close"]
        sig["latest_pnl"]         = latest["pnl"]
        sig["latest_trading_day"] = latest["trading_day"]
        sig["latest_date"]        = latest["date"]
    else:
        sig["latest_price"]       = None
        sig["latest_pnl"]         = None
        sig["latest_trading_day"] = 0
        sig["latest_date"]        = None

    sig["last_update"] = today_str

    # 判断是否完成
    completed = is_completed(new_track, scan_date)
    sig["completed"] = completed

    if completed:
        sig["verdict"] = decide_verdict(new_track, completed)
        return "completed"

    sig["verdict"] = "tracking"
    return "updated"


# ============================================================
# 文件级更新
# ============================================================

def update_signal_file(json_path: str, delay: float = 0.3, force: bool = False) -> dict:
    """更新单个信号文件里的所有信号"""
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)

    meta    = data["meta"]
    signals = data["signals"]

    print(f"\n{'='*70}")
    print(f"📂 {os.path.basename(json_path)}")
    print(f"   扫描日期: {meta['scan_date']}  |  信号数: {meta['total_signals']}")
    print(f"{'='*70}")

    # force 模式：重置所有信号的 completed 状态
    if force:
        for sig in signals:
            sig["completed"] = False

    status_counts = {"updated": 0, "completed": 0, "no_change": 0,
                     "no_data": 0, "too_new": 0}

    for i, sig in enumerate(signals, 1):
        symbol      = sig["symbol"]
        entry_price = sig.get("entry_price", 0)
        print(f"  [{i}/{len(signals)}] {symbol:12s} 入场价:{entry_price:.4f}", end="  ")

        status = update_signal(sig)
        status_counts[status] = status_counts.get(status, 0) + 1

        # 打印当前状态
        pnl        = sig.get("latest_pnl")
        t_day      = sig.get("latest_trading_day", 0)
        verdict    = sig.get("verdict", "tracking")
        pnl_str    = f"{pnl:+.2%}" if pnl is not None else "N/A"
        latest_p   = sig.get("latest_price")
        price_str  = f"{latest_p:.4f}" if latest_p else "N/A"

        verdict_icon = {
            "win": "🟢", "take_profit": "🏆", "loss": "🔴",
            "stop_loss": "💀", "neutral": "⚪", "tracking": "📈",
        }.get(verdict, "❓")

        status_label = {
            "updated":   f"第{t_day}天",
            "completed": f"✅ 完成({t_day}交易日)",
            "no_change": f"无变化(第{t_day}天)",
            "no_data":   "❌ 无数据",
            "too_new":   "🕐 太新",
        }.get(status, status)

        print(f"{status_label}  最新价:{price_str}  累计盈亏:{pnl_str}  {verdict_icon}")

        # 如果有每日明细，打印出来
        track = sig.get("daily_track", [])
        if track and status in ("updated", "completed"):
            for d in track:
                pnl_d   = d["pnl"]
                pnl_s   = f"{pnl_d:+.2%}"
                flags   = ""
                if d["hit_stop"]: flags += " [触止损]"
                if d["hit_tp"]:   flags += " [触止盈]"
                bar_len = int(abs(pnl_d) * 200)  # 最大20%对应40格
                bar_len = min(bar_len, 40)
                bar     = ("+" if pnl_d >= 0 else "-") * bar_len
                color   = "▲" if pnl_d >= 0 else "▼"
                print(f"      D{d['trading_day']:1d} {d['date']}  {d['close']:>10.4f}  "
                      f"{pnl_s:>8}  {color} {bar}{flags}")

        if delay > 0:
            time.sleep(delay)

    # 更新 meta 统计
    completed_count = sum(1 for s in signals if s.get("completed"))
    tracking_count  = len(signals) - completed_count
    today_str       = datetime.now().strftime("%Y-%m-%d")

    # 胜率只从已完成的信号里算
    completed_sigs = [s for s in signals if s.get("completed")]
    win_count  = sum(1 for s in completed_sigs if s.get("verdict") in ("win", "take_profit"))
    loss_count = sum(1 for s in completed_sigs if s.get("verdict") in ("loss", "stop_loss"))
    win_rate   = win_count / len(completed_sigs) if completed_sigs else 0

    meta["last_update"]      = today_str
    meta["completed_count"]  = completed_count
    meta["tracking_count"]   = tracking_count
    meta["win_count"]        = win_count
    meta["loss_count"]       = loss_count
    meta["win_rate"]         = round(win_rate, 4)
    meta["fully_verified"]   = (tracking_count == 0)
    meta["verified"]         = True

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    print(f"\n  {'─'*60}")
    print(f"  完成: {completed_count}/{len(signals)}  追踪中: {tracking_count}")
    if completed_sigs:
        print(f"  胜率: {win_rate:.1%}  盈利: {win_count}  亏损: {loss_count}")

    return meta


# ============================================================
# 报告生成
# ============================================================

def generate_report(scan_id: Optional[str] = None,
                    include_tracking: bool = False) -> pd.DataFrame:
    """
    生成汇总报告。
    include_tracking=True 时包含还在追踪中的信号（用最新盈亏）。
    """
    os.makedirs(REPORTS_DIR, exist_ok=True)

    manifest_path = os.path.join(SIGNALS_DIR, "manifest.json")
    if not os.path.exists(manifest_path):
        print("❌ 未找到清单文件")
        return pd.DataFrame()

    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    rows = []
    for scan in manifest["scans"]:
        if scan_id and scan["scan_id"] != scan_id:
            continue
        json_file = os.path.join(SIGNALS_DIR, scan["json_file"])
        if not os.path.exists(json_file):
            continue
        with open(json_file, "r", encoding="utf-8") as f:
            data = json.load(f)

        for sig in data["signals"]:
            completed = sig.get("completed", False)
            if not completed and not include_tracking:
                continue

            track = sig.get("daily_track", [])

            # 从 daily_track 提取各天盈亏
            def get_pnl(day):
                t = next((d for d in track if d["trading_day"] == day), None)
                return t["pnl"] if t else None

            # conditions_detail 序列化为紧凑 JSON 字符串
            cond_detail = sig.get("conditions_detail", {})
            cond_detail_str = (
                json.dumps(cond_detail, ensure_ascii=False)
                if cond_detail else ""
            )

            rows.append({
                "扫描时间":       _fmt_timestamp(sig.get("scan_timestamp", "")),
                "扫描日期":       sig["scan_date"],
                "股票代码":       sig["symbol"],
                "股票名称":       sig.get("stock_name", ""),
                "行业":           sig.get("industry", ""),
                "板块":           sig.get("market", ""),
                "地区":           sig.get("area", ""),
                "总市值(亿)":     sig.get("total_mv_yi"),
                "流通市值(亿)":   sig.get("circ_mv_yi"),
                "PE_TTM":         sig.get("pe_ttm"),
                "PB":             sig.get("pb"),
                "策略":           sig["strategy"],
                "入场价":         sig["entry_price"],
                "扫描价":         sig.get("scan_price"),
                "止损价":         sig.get("stop_loss"),
                "止盈价":         sig.get("take_profit"),
                "信号强度":       sig.get("signal_strength"),
                "最新价":         sig.get("latest_price"),
                "最新盈亏":       sig.get("latest_pnl"),
                "当前交易日":     sig.get("latest_trading_day"),
                "D1盈亏":         get_pnl(1),
                "D2盈亏":         get_pnl(2),
                "D3盈亏":         get_pnl(3),
                "D4盈亏":         get_pnl(4),
                "D5盈亏":         get_pnl(5),
                "D6盈亏":         get_pnl(6),
                "D7盈亏":         get_pnl(7),
                "触发止损":       any(d["hit_stop"] for d in track),
                "触发止盈":       any(d["hit_tp"]   for d in track),
                "是否完成":       completed,
                "最终裁决":       sig.get("verdict", "tracking"),
                "最后更新":       sig.get("last_update"),
                "条件详情":       cond_detail_str,
            })

    if not rows:
        print("⚠️  没有可报告的信号数据")
        return pd.DataFrame()

    df = pd.DataFrame(rows)

    print("\n" + "="*70)
    print(f"📊 盈亏报告  ({'含追踪中' if include_tracking else '仅完成'})")
    print("="*70)

    total     = len(df)
    completed = df["是否完成"].sum()
    tracking  = total - completed

    print(f"  信号总数: {total}  已完成: {completed}  追踪中: {tracking}")

    if completed > 0:
        done = df[df["是否完成"]]
        wins   = done["最终裁决"].isin(["win", "take_profit"]).sum()
        losses = done["最终裁决"].isin(["loss", "stop_loss"]).sum()
        print(f"  已完成胜率: {wins}/{completed} = {wins/completed:.1%}  "
              f"盈利:{wins}  亏损:{losses}")

        for col in ["D1盈亏", "D3盈亏", "D5盈亏", "D7盈亏"]:
            valid = done[col].dropna()
            if len(valid) > 0:
                print(f"  {col}  均值:{valid.mean():+.2%}  "
                      f"最好:{valid.max():+.2%}  最差:{valid.min():+.2%}")

    if tracking > 0:
        in_progress = df[~df["是否完成"]]
        print(f"\n  追踪中信号最新盈亏:")
        for _, row in in_progress.iterrows():
            pnl = row["最新盈亏"]
            pnl_s = f"{pnl:+.2%}" if pnl is not None else "N/A"
            print(f"    {row['股票代码']:10s} 第{row['当前交易日']}天  最新盈亏: {pnl_s}")

    print("\n  按策略:")
    for strategy, group in df.groupby("策略"):
        done_g = group[group["是否完成"]]
        g_wins = done_g["最终裁决"].isin(["win", "take_profit"]).sum()
        g_done = len(done_g)
        d7_vals = done_g["D7盈亏"].dropna()
        d7_str  = f"{d7_vals.mean():+.2%}" if len(d7_vals) > 0 else "N/A"
        latest_vals = group["最新盈亏"].dropna()
        latest_str  = f"{latest_vals.mean():+.2%}" if len(latest_vals) > 0 else "N/A"
        print(f"    {strategy:<12} 信号:{len(group):3d}  "
              f"完成胜率:{g_wins}/{g_done}  "
              f"D7均值:{d7_str}  当前均值:{latest_str}")

    ts          = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_path = os.path.join(REPORTS_DIR, f"pnl_report_{ts}.csv")
    df.to_csv(report_path, index=False, encoding="utf-8-sig")
    print(f"\n  📁 报告: {report_path}")

    # 更新 index.json 供看板使用
    csv_files = sorted(
        [f for f in os.listdir(REPORTS_DIR) if f.startswith("pnl_report_") and f.endswith(".csv")],
        reverse=True
    )
    index_path = os.path.join(REPORTS_DIR, "index.json")
    with open(index_path, "w", encoding="utf-8") as f:
        json.dump([{"name": n} for n in csv_files], f, ensure_ascii=False)

    return df


# ============================================================
# CLI 入口
# ============================================================

def get_latest_scan_id() -> Optional[str]:
    manifest_path = os.path.join(SIGNALS_DIR, "manifest.json")
    if not os.path.exists(manifest_path):
        return None
    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    return manifest["scans"][-1]["scan_id"] if manifest["scans"] else None


_LAST_RUN_FILE   = os.path.join(SIGNALS_DIR, ".last_run")
_THROTTLE_SECONDS = 3600  # 1 小时


def _check_throttle(force: bool) -> bool:
    """
    检查是否在冷却期内。
    返回 True 表示应该跳过本次执行，False 表示可以继续。
    """
    if force:
        return False
    if not os.path.exists(_LAST_RUN_FILE):
        return False
    try:
        with open(_LAST_RUN_FILE, "r") as f:
            last_ts = datetime.fromisoformat(f.read().strip())
        elapsed = (datetime.now() - last_ts).total_seconds()
        if elapsed < _THROTTLE_SECONDS:
            remaining = int(_THROTTLE_SECONDS - elapsed)
            print(f"⏳ 距上次运行仅 {int(elapsed // 60)} 分 {int(elapsed % 60)} 秒，"
                  f"冷却期剩余 {remaining // 60} 分 {remaining % 60} 秒。"
                  f"如需强制执行请加 --force")
            return True
    except Exception:
        pass
    return False


def _mark_run():
    """记录本次运行时间"""
    os.makedirs(SIGNALS_DIR, exist_ok=True)
    with open(_LAST_RUN_FILE, "w") as f:
        f.write(datetime.now().isoformat())


def main():
    parser = argparse.ArgumentParser(description="股票信号每日盈亏跟踪器 v3")
    parser.add_argument("--scan-id", type=str,  default=None,
                        help="指定扫描ID，不填则取最新")
    parser.add_argument("--all",     action="store_true",
                        help="更新所有未完成的扫描")
    parser.add_argument("--report",  action="store_true",
                        help="只生成报告，不拉取新数据")
    parser.add_argument("--report-all", action="store_true",
                        help="生成报告时包含追踪中的信号")
    parser.add_argument("--force",   action="store_true",
                        help="强制重新拉取，包括已完成的信号")
    parser.add_argument("--delay",   type=float, default=0.3,
                        help="API 请求间隔(秒)")
    args = parser.parse_args()

    if args.report or args.report_all:
        generate_report(
            scan_id=args.scan_id,
            include_tracking=args.report_all
        )
        return

    # 冷却期检查（--report 和 --force 不受限制）
    if _check_throttle(args.force):
        return

    manifest_path = os.path.join(SIGNALS_DIR, "manifest.json")
    if not os.path.exists(manifest_path):
        print("❌ 未找到信号清单，请先运行 save_signals.py")
        return

    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    if args.all:
        to_update = [s for s in manifest["scans"]
                     if not s.get("fully_verified") or args.force]
        if not to_update:
            print("✅ 所有信号均已完成7天追踪")
            generate_report(include_tracking=False)
            return
    elif args.scan_id:
        to_update = [s for s in manifest["scans"]
                     if s["scan_id"] == args.scan_id]
    else:
        latest_id = get_latest_scan_id()
        if not latest_id:
            print("❌ 没有找到任何扫描记录")
            return
        to_update = [s for s in manifest["scans"]
                     if s["scan_id"] == latest_id]

    if not to_update:
        print("❌ 未找到需要更新的记录")
        return

    _mark_run()

    for scan_meta in to_update:
        json_file = os.path.join(SIGNALS_DIR, scan_meta["json_file"])
        if not os.path.exists(json_file):
            print(f"⚠️  文件不存在: {json_file}")
            continue
        result_meta = update_signal_file(
            json_file, delay=args.delay, force=args.force
        )

        # 更新 manifest 里的摘要
        for s in manifest["scans"]:
            if s["scan_id"] == scan_meta["scan_id"]:
                s["fully_verified"]  = result_meta.get("fully_verified", False)
                s["verified"]        = result_meta.get("verified", True)
                s["last_update"]     = result_meta.get("last_update")
                s["win_rate"]        = result_meta.get("win_rate")
                s["completed_count"] = result_meta.get("completed_count", 0)
                s["tracking_count"]  = result_meta.get("tracking_count", 0)
                # 兼容旧字段
                s["pending_count"]   = result_meta.get("tracking_count", 0)

    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    generate_report(
        scan_id=args.scan_id if not args.all else None,
        include_tracking=True   # 更新后顺便显示追踪中的状态
    )


if __name__ == "__main__":
    main()
