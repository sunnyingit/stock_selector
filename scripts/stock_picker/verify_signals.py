#!/usr/bin/env python3
"""
股票信号每日盈亏跟踪器 v4.1

修复清单（相对 v4）：
  [v4.1] 冷却期改为"当天是否已执行过"判断，替代原来的23小时时间差，
         与 save_signals.py v5.1 的一天一文件策略保持一致；
         .last_run 文件存日期字符串（YYYY-MM-DD），而非 ISO 时间戳。

继承 v4 全部修复：
  [Fix-1] entry_price 改用次日开盘价（而非信号当天收盘价），贴近实际买入
  [Fix-2] is_completed 节假日容错收紧：至少需要 5 个交易日数据才能触发容错
  [Fix-3] decide_verdict 同天双触（hit_stop + hit_tp）改用收盘价判断，不再无脑判 stop_loss
  [Fix-4] 报告字段名加"累计"前缀，避免与当日涨跌幅歧义
  [Fix-5] （已废弃）原23小时冷却，改为 v4.1 基于日期的判断

使用方法：
  python verify_returns.py                    # 更新最新一次扫描（今天已跑过则跳过）
  python verify_returns.py --all              # 更新所有未完成的
  python verify_returns.py --scan-id xxx      # 更新指定扫描
  python verify_returns.py --report           # 生成汇总报告
  python verify_returns.py --report-all       # 汇总所有（含未完成）
  python verify_returns.py --force            # 强制执行，忽略今日已跑检测
"""

import json
import os
import argparse
import time
from datetime import datetime, timedelta
from typing import Optional, List, Dict

import pandas as pd
import tushare as ts

# token 优先取环境变量 TUSHARE_TOKEN，否则用项目默认 token
_TUSHARE_TOKEN = os.environ.get("TUSHARE_TOKEN", "474912a1549b5d7e04acd729ba06cb5880a9e3624e1eaea0f301ecee")
ts.set_token(_TUSHARE_TOKEN)
_pro = ts.pro_api()

SIGNALS_DIR = "signal_lists"
REPORTS_DIR = "verify_reports"
TRACK_DAYS  = 7     # 跟踪的交易日天数
MAX_HOLIDAY = 3     # [Fix-2] 节假日容忍：最多允许连续缺失 3 个交易日


def _fmt_timestamp(ts_str: str) -> str:
    """将 '20260509_163640' 格式化为 '2026-05-09 16:36:40'"""
    try:
        return datetime.strptime(ts_str, "%Y%m%d_%H%M%S").strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return ts_str


# ============================================================
# 价格获取
# ============================================================

def fetch_ohlcv(symbol: str, signal_date_str: str) -> Optional[pd.DataFrame]:
    """
    获取从信号日（含当天）到今天的 OHLCV 日线数据（tushare 不复权，后续可改前复权）。

    返回: DataFrame，index 为 date（datetime），含 Open/High/Low/Close/Volume
          失败返回 None
    """
    try:
        ts_code    = symbol.replace(".SS", ".SH")
        # 往前多取 15 个日历日缓冲：当 signal_date 落在节假日时，
        # 仍能取到信号日之前最近的交易日（真正的"观察日"），避免漏算次日入场
        start_date = (datetime.strptime(signal_date_str, "%Y-%m-%d") - timedelta(days=15)).strftime("%Y%m%d")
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

def signal_pos(df: pd.DataFrame, signal_date_str: str) -> int:
    """
    返回"信号观察日"在 df 中的位置索引：≤ signal_date 的最后一个交易日。
    若 signal_date 早于所有数据（异常），返回 0。
    """
    try:
        sd = pd.to_datetime(signal_date_str)
    except Exception:
        return 0
    le = df.index[df.index <= sd]
    if len(le) == 0:
        return 0
    return df.index.get_loc(le[-1])


def build_daily_track(df: pd.DataFrame,
                      signal_date_str: str,
                      entry_price: float,
                      stop_loss: float,
                      take_profit: float) -> List[Dict]:
    """
    把 OHLCV 数据转成每日盈亏跟踪列表。

    规则（按日期定位，兼容信号日为节假日的情况）：
      signal_pos = ≤signal_date 的最后一个交易日（观察日），不计入 trading_day
      其后第1个交易日（实际买入日） → trading_day=1
      其后第n个交易日              → trading_day=n
      最多取 TRACK_DAYS 个交易日

    pnl = (当天收盘 - entry_price) / entry_price，即相对买入价的累计盈亏。
    """
    track = []

    sidx = signal_pos(df, signal_date_str)
    # 观察日之后才是持仓日
    trading_rows = df.iloc[sidx + 1: sidx + 1 + TRACK_DAYS]

    for trading_day, (date_idx, row) in enumerate(trading_rows.iterrows(), start=1):
        close = float(row["Close"])
        low   = float(row["Low"])
        high  = float(row["High"])

        pnl = round((close - entry_price) / entry_price, 4) if entry_price > 0 else 0.0

        hit_stop = bool(stop_loss   > 0 and low  <= stop_loss)
        hit_tp   = bool(take_profit > 0 and high >= take_profit)

        track.append({
            "date":        date_idx.strftime("%Y-%m-%d"),
            "trading_day": trading_day,
            "close":       round(close, 4),
            "pnl":         pnl,       # 累计盈亏（相对 entry_price）
            "hit_stop":    hit_stop,
            "hit_tp":      hit_tp,
        })

    return track


# ============================================================
# 裁决逻辑（Fix-3）
# ============================================================

def decide_verdict(track: List[Dict], completed: bool) -> str:
    """
    根据每日跟踪记录给出裁决。
    只有 completed=True（满7个交易日）才给最终裁决，否则返回 'tracking'。

    优先级（按天顺序扫描）：
      1. 同天 hit_stop + hit_tp → 用收盘 pnl 判断（无法确定盘中先后顺序）
      2. 只触止损 → stop_loss
      3. 只触止盈 → take_profit
      4. 未触及止损止盈 → 用第7天收盘 pnl 判断 win / loss / neutral
    """
    if not completed or not track:
        return "tracking"

    for d in track:
        both = d["hit_stop"] and d["hit_tp"]
        if both:
            # [Fix-3] 同天双触：用当天收盘价判断最终方向
            return "take_profit" if d["pnl"] >= 0 else "stop_loss"
        if d["hit_stop"]:
            return "stop_loss"
        if d["hit_tp"]:
            return "take_profit"

    final_pnl = track[-1]["pnl"]
    if final_pnl >  0.02:
        return "win"
    if final_pnl < -0.02:
        return "loss"
    return "neutral"


# ============================================================
# 完成判断（Fix-2）
# ============================================================

def is_completed(track: List[Dict], signal_date_str: str) -> bool:
    """
    判断是否已满 7 个交易日。

    正常：track 里有 7 条记录。
    节假日容错：track 至少有 5 条（原来是2条，过于宽松），
                且信号发出已超过 (7 + MAX_HOLIDAY) 个日历天。
    """
    n = len(track)
    if n >= TRACK_DAYS:
        return True

    # [Fix-2] 节假日容错门槛提高到 5 条
    if n >= 5:
        try:
            signal_date  = datetime.strptime(signal_date_str, "%Y-%m-%d")
            days_elapsed = (datetime.now() - signal_date).days
            if days_elapsed >= TRACK_DAYS + MAX_HOLIDAY:
                return True
        except Exception:
            pass

    return False


# ============================================================
# 单条信号更新（Fix-1）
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
    entry_price = sig.get("entry_price", 0) or 0
    stop_loss   = sig.get("stop_loss",   0) or 0
    take_profit = sig.get("take_profit", 0) or 0
    today_str   = datetime.now().strftime("%Y-%m-%d")

    if sig.get("completed"):
        return "no_change"

    try:
        days_elapsed = (datetime.now() - datetime.strptime(scan_date, "%Y-%m-%d")).days
    except Exception:
        days_elapsed = 0

    if days_elapsed < 1:
        return "too_new"

    df = fetch_ohlcv(symbol, scan_date)
    if df is None or df.empty:
        return "no_data"

    # 定位信号观察日（兼容节假日），其后第一个交易日才是入场日
    sidx = signal_pos(df, scan_date)
    if len(df) <= sidx + 1:
        return "too_new"   # 信号日之后还没有交易日数据（如刚扫描完、次日未开盘）

    # [Fix-1] 用次日开盘价作为 entry_price，贴近实际买入
    if entry_price <= 0:
        sig["entry_price"] = round(float(df.iloc[sidx + 1]["Open"]), 4)
        entry_price = sig["entry_price"]

    new_track = build_daily_track(df, scan_date, entry_price, stop_loss, take_profit)

    old_track     = sig.get("daily_track", [])
    old_last_date = old_track[-1]["date"] if old_track else ""
    new_last_date = new_track[-1]["date"] if new_track else ""

    if new_last_date == old_last_date and old_track:
        return "no_change"

    sig["daily_track"] = new_track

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

        pnl       = sig.get("latest_pnl")
        t_day     = sig.get("latest_trading_day", 0)
        verdict   = sig.get("verdict", "tracking")
        pnl_str   = f"{pnl:+.2%}" if pnl is not None else "N/A"
        latest_p  = sig.get("latest_price")
        price_str = f"{latest_p:.4f}" if latest_p else "N/A"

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

        # 打印每日明细
        track = sig.get("daily_track", [])
        if track and status in ("updated", "completed"):
            for d in track:
                pnl_d  = d["pnl"]
                pnl_s  = f"{pnl_d:+.2%}"
                flags  = ""
                if d["hit_stop"]: flags += " [触止损]"
                if d["hit_tp"]:   flags += " [触止盈]"
                bar_len = min(int(abs(pnl_d) * 200), 40)
                bar     = ("+" if pnl_d >= 0 else "-") * bar_len
                arrow   = "▲" if pnl_d >= 0 else "▼"
                print(f"      D{d['trading_day']:1d} {d['date']}  {d['close']:>10.4f}  "
                      f"{pnl_s:>8}  {arrow} {bar}{flags}")

        if delay > 0:
            time.sleep(delay)

    # 更新 meta 统计
    completed_sigs  = [s for s in signals if s.get("completed")]
    completed_count = len(completed_sigs)
    tracking_count  = len(signals) - completed_count

    win_count  = sum(1 for s in completed_sigs if s.get("verdict") in ("win", "take_profit"))
    loss_count = sum(1 for s in completed_sigs if s.get("verdict") in ("loss", "stop_loss"))
    win_rate   = win_count / len(completed_sigs) if completed_sigs else 0

    meta["last_update"]      = datetime.now().strftime("%Y-%m-%d")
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
    print(f"  状态分布: {status_counts}")

    return meta


# ============================================================
# 报告生成（Fix-4：字段名加"累计"前缀）
# ============================================================

def generate_report(scan_id: Optional[str] = None,
                    include_tracking: bool = False) -> pd.DataFrame:
    """生成汇总报告，pnl 字段名加"累计"前缀避免歧义。"""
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

            def get_pnl(day):
                t = next((d for d in track if d["trading_day"] == day), None)
                return t["pnl"] if t else None

            cond_detail     = sig.get("conditions_detail", {})
            cond_detail_str = json.dumps(cond_detail, ensure_ascii=False) if cond_detail else ""

            rows.append({
                "扫描时间":           _fmt_timestamp(sig.get("scan_timestamp", "")),
                "扫描日期":           sig["scan_date"],
                "股票代码":           sig["symbol"],
                "股票名称":           sig.get("stock_name", ""),
                "行业":               sig.get("industry", ""),
                "板块":               sig.get("market", ""),
                "地区":               sig.get("area", ""),
                "总市值(亿)":         sig.get("total_mv_yi"),
                "流通市值(亿)":       sig.get("circ_mv_yi"),
                "PE_TTM":             sig.get("pe_ttm"),
                "PB":                 sig.get("pb"),
                "策略":               sig["strategy"],
                "入场价":             sig["entry_price"],      # [Fix-1] 次日开盘价
                "扫描价":             sig.get("scan_price"),   # 信号当天收盘（仅参考）
                "止损价":             sig.get("stop_loss"),
                "止盈价":             sig.get("take_profit"),
                "信号强度":           sig.get("signal_strength"),
                "最新价":             sig.get("latest_price"),
                "最新累计盈亏":       sig.get("latest_pnl"),   # [Fix-4] 加"累计"
                "当前交易日":         sig.get("latest_trading_day"),
                "D1累计盈亏":         get_pnl(1),              # [Fix-4]
                "D2累计盈亏":         get_pnl(2),
                "D3累计盈亏":         get_pnl(3),
                "D4累计盈亏":         get_pnl(4),
                "D5累计盈亏":         get_pnl(5),
                "D6累计盈亏":         get_pnl(6),
                "D7累计盈亏":         get_pnl(7),
                "触发止损":           any(d["hit_stop"] for d in track),
                "触发止盈":           any(d["hit_tp"]   for d in track),
                "是否完成":           completed,
                "最终裁决":           sig.get("verdict", "tracking"),
                "最后更新":           sig.get("last_update"),
                "条件详情":           cond_detail_str,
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
        done   = df[df["是否完成"]]
        wins   = done["最终裁决"].isin(["win", "take_profit"]).sum()
        losses = done["最终裁决"].isin(["loss", "stop_loss"]).sum()
        print(f"  已完成胜率: {wins}/{completed} = {wins/completed:.1%}  "
              f"盈利:{wins}  亏损:{losses}")

        for col in ["D1累计盈亏", "D3累计盈亏", "D5累计盈亏", "D7累计盈亏"]:
            valid = done[col].dropna()
            if len(valid) > 0:
                print(f"  {col}  均值:{valid.mean():+.2%}  "
                      f"最好:{valid.max():+.2%}  最差:{valid.min():+.2%}")

    if tracking > 0 and include_tracking:
        in_progress = df[~df["是否完成"]]
        print(f"\n  追踪中信号最新盈亏:")
        for _, row in in_progress.iterrows():
            pnl   = row["最新累计盈亏"]
            pnl_s = f"{pnl:+.2%}" if pnl is not None else "N/A"
            print(f"    {row['股票代码']:10s} 第{row['当前交易日']}天  累计盈亏: {pnl_s}")

    print("\n  按策略:")
    for strategy, group in df.groupby("策略"):
        done_g   = group[group["是否完成"]]
        g_wins   = done_g["最终裁决"].isin(["win", "take_profit"]).sum()
        g_done   = len(done_g)
        d7_vals  = done_g["D7累计盈亏"].dropna()
        d7_str   = f"{d7_vals.mean():+.2%}" if len(d7_vals) > 0 else "N/A"
        lat_vals = group["最新累计盈亏"].dropna()
        lat_str  = f"{lat_vals.mean():+.2%}" if len(lat_vals) > 0 else "N/A"
        print(f"    {strategy:<12} 信号:{len(group):3d}  "
              f"完成胜率:{g_wins}/{g_done}  "
              f"D7均值:{d7_str}  当前均值:{lat_str}")

    ts_str      = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_path = os.path.join(REPORTS_DIR, f"pnl_report_{ts_str}.csv")
    df.to_csv(report_path, index=False, encoding="utf-8-sig")
    print(f"\n  📁 报告: {report_path}")

    csv_files  = sorted(
        [f for f in os.listdir(REPORTS_DIR)
         if f.startswith("pnl_report_") and f.endswith(".csv")],
        reverse=True
    )
    index_path = os.path.join(REPORTS_DIR, "index.json")
    with open(index_path, "w", encoding="utf-8") as f:
        json.dump([{"name": n} for n in csv_files], f, ensure_ascii=False)

    return df


# ============================================================
# CLI
# ============================================================

def get_latest_scan_id() -> Optional[str]:
    manifest_path = os.path.join(SIGNALS_DIR, "manifest.json")
    if not os.path.exists(manifest_path):
        return None
    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    return manifest["scans"][-1]["scan_id"] if manifest["scans"] else None


# [v4.1] 冷却机制：改为基于日期的"今天是否已跑"判断
_LAST_RUN_FILE = os.path.join(SIGNALS_DIR, ".last_run")


def _check_throttle(force: bool) -> bool:
    """
    今天已经执行过则返回 True（跳过），否则返回 False（正常执行）。
    --force 时无视此检测。
    """
    if force:
        return False
    if not os.path.exists(_LAST_RUN_FILE):
        return False
    try:
        with open(_LAST_RUN_FILE, "r") as f:
            last_run_date = f.read().strip()
        today_str = datetime.now().strftime("%Y-%m-%d")
        if last_run_date == today_str:
            print(f"⏳ 今日 [{today_str}] 已执行过，跳过。如需强制执行请加 --force")
            return True
    except Exception:
        pass
    return False


def _mark_run():
    """记录今天已执行（写入日期字符串 YYYY-MM-DD）"""
    os.makedirs(SIGNALS_DIR, exist_ok=True)
    with open(_LAST_RUN_FILE, "w") as f:
        f.write(datetime.now().strftime("%Y-%m-%d"))


def main():
    parser = argparse.ArgumentParser(description="股票信号每日盈亏跟踪器 v4.1")
    parser.add_argument("--scan-id",    type=str,  default=None)
    parser.add_argument("--all",        action="store_true")
    parser.add_argument("--report",     action="store_true")
    parser.add_argument("--report-all", action="store_true")
    parser.add_argument("--force",      action="store_true")
    parser.add_argument("--delay",      type=float, default=0.3)
    args = parser.parse_args()

    if args.report or args.report_all:
        generate_report(
            scan_id=args.scan_id,
            include_tracking=args.report_all
        )
        return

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

        for s in manifest["scans"]:
            if s["scan_id"] == scan_meta["scan_id"]:
                s["fully_verified"]  = result_meta.get("fully_verified", False)
                s["verified"]        = result_meta.get("verified", True)
                s["last_update"]     = result_meta.get("last_update")
                s["win_rate"]        = result_meta.get("win_rate")
                s["completed_count"] = result_meta.get("completed_count", 0)
                s["tracking_count"]  = result_meta.get("tracking_count", 0)
                s["pending_count"]   = result_meta.get("tracking_count", 0)

    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    generate_report(
        scan_id=args.scan_id if not args.all else None,
        include_tracking=True
    )


if __name__ == "__main__":
    main()
