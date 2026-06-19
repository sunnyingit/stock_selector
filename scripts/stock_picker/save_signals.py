#!/usr/bin/env python3
"""
股票信号保存器 v5.1
运行选股策略并将结果保存为标准列表格式，供 verify_returns.py 每日跟踪使用

核心改进（v5.1）：
    - 一天只生成一个文件：scan_id 从 strategy_timestamp 改为 strategy_date，
      同天同策略重复跑时默认跳过，使用 --force 可强制覆盖
    - 继承 v5 全部改进：重复信号归属第一次扫描、同批次去重、止盈清零修复、
      止盈合并取 max、边界日期修复、restore 并发修改修复

使用方法:
    python save_signals.py --strategy all --max-stocks 20
    python save_signals.py --strategy all --force   # 强制覆盖今日已有文件
    python save_signals.py --strategy reversal --max-stocks 50
"""

import json
import os
import sys
import argparse
import shutil
import pandas as pd
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

try:
    from stock_scanner import StockScanner
    print("✅ 已从 stock_scanner.py 导入 StockScanner")
except ImportError as e:
    print(f"⚠️  导入 StockScanner 失败: {e}")
    sys.exit(1)

SIGNALS_DIR  = "signal_lists"
ARCHIVE_DIR  = os.path.join(SIGNALS_DIR, "archive")
SIGNAL_EXPIRE_DAYS = 15


def ensure_dirs():
    os.makedirs(SIGNALS_DIR, exist_ok=True)
    os.makedirs(ARCHIVE_DIR, exist_ok=True)


# ══════════════════════════════════════════════════════════════════
# 归档管理
# ══════════════════════════════════════════════════════════════════

def archive_expired_signals():
    """将过期的信号文件移动到归档目录"""
    ensure_dirs()

    manifest_path = os.path.join(SIGNALS_DIR, "manifest.json")
    if not os.path.exists(manifest_path):
        return []

    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    cutoff_date = (
        datetime.now() - timedelta(days=SIGNAL_EXPIRE_DAYS)
    ).replace(hour=0, minute=0, second=0, microsecond=0)

    archived_scans = []
    active_scans   = []

    for scan in manifest.get("scans", []):
        scan_date  = datetime.strptime(scan.get("scan_date", "2000-01-01"), "%Y-%m-%d")
        json_file  = scan.get("json_file")
        if not json_file:
            continue

        json_path    = os.path.join(SIGNALS_DIR, json_file)
        archive_path = os.path.join(ARCHIVE_DIR, json_file)

        should_archive = False
        if scan_date < cutoff_date:
            should_archive = True
        else:
            if os.path.exists(json_path):
                with open(json_path, "r", encoding="utf-8") as f:
                    data = json.load(f)
                signals = data.get("signals", [])
                if signals and all(s.get("completed", False) for s in signals):
                    should_archive = True

        if should_archive:
            if os.path.exists(json_path):
                shutil.move(json_path, archive_path)
                print(f"📦 归档: {json_file} (扫描日期: {scan.get('scan_date')})")
            scan["archived"]     = True
            scan["archive_date"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            archived_scans.append(scan)
        else:
            active_scans.append(scan)

    manifest["scans"]               = active_scans
    manifest["archived_scans"]      = manifest.get("archived_scans", []) + archived_scans
    manifest["last_archive_check"]  = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    if archived_scans:
        print(f"\n📦 已归档 {len(archived_scans)} 个过期信号文件")
    return archived_scans


# ══════════════════════════════════════════════════════════════════
# 加载现有信号（用于跨扫描去重 + 归属判断）
# ══════════════════════════════════════════════════════════════════

def load_existing_signals() -> dict:
    """
    加载 SIGNAL_EXPIRE_DAYS 天内所有 active 扫描的信号。

    返回格式：
    {
        "symbol": {
            "record":      {...},       # 原始信号记录（来自第一次扫描）
            "scan_id":     "...",       # 第一次扫描的 scan_id  ← 归属关键
            "json_path":   "...",       # 第一次扫描的 json 文件路径
            "first_seen":  "2024-01-01",
            "repeat_count": 1,
            "appearances": [...]
        }
    }
    """
    existing = {}

    manifest_path = os.path.join(SIGNALS_DIR, "manifest.json")
    if not os.path.exists(manifest_path):
        return existing

    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    cutoff_date = (
        datetime.now() - timedelta(days=SIGNAL_EXPIRE_DAYS)
    ).replace(hour=0, minute=0, second=0, microsecond=0)

    scans = sorted(
        manifest.get("scans", []),
        key=lambda s: s.get("scan_date", "2000-01-01")
    )

    for scan in scans:
        scan_date = datetime.strptime(scan.get("scan_date", "2000-01-01"), "%Y-%m-%d")
        if scan_date < cutoff_date:
            continue

        json_file = scan.get("json_file")
        if not json_file:
            continue

        json_path = os.path.join(SIGNALS_DIR, json_file)
        if not os.path.exists(json_path):
            continue

        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        for signal in data.get("signals", []):
            symbol = signal.get("symbol")
            if not symbol:
                continue

            if symbol not in existing:
                existing[symbol] = {
                    "record":       signal,
                    "scan_id":      scan.get("scan_id"),
                    "json_path":    json_path,
                    "first_seen":   scan.get("scan_date"),
                    "repeat_count": signal.get("repeat_count", 1),
                    "appearances":  signal.get("appearances", []),
                }
            else:
                existing[symbol]["repeat_count"] += 1
                existing[symbol]["appearances"].append({
                    "date":     scan.get("scan_date"),
                    "strength": signal.get("signal_strength"),
                    "price":    signal.get("entry_price"),
                    "strategy": signal.get("strategy"),
                })

    return existing


# ══════════════════════════════════════════════════════════════════
# 信号合并
# ══════════════════════════════════════════════════════════════════

def merge_signal(existing: dict, new_signal: dict, scan_date: str) -> tuple:
    """
    合并新旧信号。

    返回：
        (merged_record, is_repeat)
        - merged_record : 合并后的完整记录
        - is_repeat     : True = 该信号已在第一次扫描里存在，调用方应回写原始文件
                          False = 全新信号

    合并规则：
        1. 15天内首次出现 → 创建新记录，is_repeat=False
        2. 15天内已出现 且 未 completed → 更新第一次扫描的记录，is_repeat=True
        3. 15天内已出现 且 已 completed → 视为新一波行情，创建新记录，is_repeat=False
    """
    symbol = new_signal.get("symbol")
    appearance_entry = {
        "date":     scan_date,
        "strength": new_signal.get("signal_strength"),
        "price":    new_signal.get("entry_price"),
        "strategy": new_signal.get("strategy"),
    }

    if symbol not in existing:
        new_signal["first_seen"]    = scan_date
        new_signal["repeat_count"]  = 1
        new_signal["appearances"]   = [appearance_entry]
        new_signal["daily_returns"] = {}
        new_signal["cumulative_pnl"] = None
        return new_signal, False

    existing_record = existing[symbol]["record"]

    if existing_record.get("completed", False):
        new_signal["first_seen"]    = scan_date
        new_signal["repeat_count"]  = 1
        new_signal["appearances"]   = [appearance_entry]
        new_signal["daily_returns"] = {}
        new_signal["cumulative_pnl"] = None
        return new_signal, False

    merged = existing_record.copy()

    merged["repeat_count"] = existing_record.get("repeat_count", 1) + 1
    appearances = list(existing_record.get("appearances", []))
    appearances.append(appearance_entry)
    merged["appearances"] = appearances

    old_strength = merged.get("signal_strength") or 0
    new_strength = new_signal.get("signal_strength") or 0
    merged["signal_strength"] = max(old_strength, new_strength)

    old_stop = merged.get("stop_loss") or 0
    new_stop = new_signal.get("stop_loss") or 0
    merged["stop_loss"] = max(old_stop, new_stop)

    old_target = merged.get("take_profit") or None
    new_target = new_signal.get("take_profit") or None
    if old_target is None and new_target is None:
        merged["take_profit"] = None
    elif old_target is None:
        merged["take_profit"] = new_target
    elif new_target is None:
        merged["take_profit"] = old_target
    else:
        merged["take_profit"] = max(old_target, new_target)

    old_strategy = merged.get("strategy", "")
    new_strategy = new_signal.get("strategy", "")
    if new_strategy and new_strategy not in old_strategy:
        merged["strategy"] = f"{old_strategy}+{new_strategy}" if old_strategy else new_strategy

    merged["latest_reappear_price"] = new_signal.get("entry_price")
    merged["latest_reappear_date"]  = scan_date

    old_detail = merged.get("conditions_detail") or {}
    new_detail = new_signal.get("conditions_detail") or {}
    if new_detail:
        merged["conditions_detail"] = {**old_detail, **new_detail}

    return merged, True


# ══════════════════════════════════════════════════════════════════
# 多日收益率字段初始化
# ══════════════════════════════════════════════════════════════════

def init_daily_returns(signal_record: dict, days: int = 7) -> dict:
    """初始化 D1~D{days} 字段（实际计算由 verify_returns.py 负责）"""
    if "daily_returns" not in signal_record:
        signal_record["daily_returns"] = {}
    for d in range(1, days + 1):
        signal_record["daily_returns"].setdefault(f"D{d}", None)
    return signal_record


# ══════════════════════════════════════════════════════════════════
# 今日文件检测
# ══════════════════════════════════════════════════════════════════

def get_today_scan_id(strategy: str) -> tuple:
    """
    返回今日的 scan_id 和 json_path。
    v5.1: scan_id = strategy_date，一天只生成一个文件。
    """
    scan_date = datetime.now().strftime('%Y-%m-%d')
    scan_id   = f"{strategy}_{scan_date}"
    json_path = os.path.join(SIGNALS_DIR, f"{scan_id}.json")
    return scan_id, json_path, scan_date


def check_today_file_exists(strategy: str) -> tuple:
    """
    检查今日信号文件是否已存在。

    返回：
        (exists: bool, json_path: str, scan_id: str)
    """
    scan_id, json_path, _ = get_today_scan_id(strategy)
    return os.path.exists(json_path), json_path, scan_id


# ══════════════════════════════════════════════════════════════════
# 核心保存逻辑
# ══════════════════════════════════════════════════════════════════

def save_signal_list(results_df, strategy: str, merge: bool = True, force: bool = False) -> str:
    """
    将扫描结果保存为标准信号列表。

    核心变化（v5.1）：
        - scan_id = strategy_date（不含时间戳），同天同策略只生成一个文件
        - force=True 时强制覆盖今日已有文件（同时更新 manifest）
        - 重复信号不写入新扫描文件，而是直接回写到第一次扫描的 json 文件
        - 新扫描文件只包含本次真正新出现的信号
    """
    ensure_dirs()
    archived = archive_expired_signals()

    scan_id, json_path, scan_date = get_today_scan_id(strategy)

    # ── 今日文件已存在且非 force 模式：直接返回 ──────────────────
    if os.path.exists(json_path) and not force:
        print(f"\n⚠️  今日信号文件已存在，跳过保存: {json_path}")
        print(f"💡 如需重新扫描，请使用 --force 参数强制覆盖")
        return json_path

    if os.path.exists(json_path) and force:
        print(f"\n🔁 --force 模式：覆盖今日已有文件 {json_path}")

    # 加载历史信号（跨扫描去重）
    existing_signals = load_existing_signals() if merge else {}

    # 用于回写的：{json_path: [updated_record, ...]}
    files_to_update: dict[str, list] = {}

    new_signal_records = []   # 只放本次真正新的信号
    new_count    = 0
    merged_count = 0

    for _, row in results_df.iterrows():
        # 解析 conditions_detail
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

        take_profit_val = row.get("take_profit")
        take_profit_val = float(take_profit_val) if take_profit_val else None

        new_record = {
            # 核心标识
            "scan_id":          scan_id,
            "scan_date":        scan_date,
            "scan_timestamp":   datetime.now().strftime('%Y%m%d_%H%M%S'),
            # 股票信息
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
            # 入场信息
            "entry_price":      float(row.get("signal_price", 0)),
            "scan_price":       float(row.get("latest_price", 0) or 0),
            "stop_loss":        float(row.get("stop_loss", 0) or 0),
            "take_profit":      take_profit_val,
            "signal_strength":  float(row.get("signal_strength", 0) or 0),
            # 条件详情
            "conditions_detail": conditions_detail,
            # 去重合并字段
            "first_seen":       scan_date,
            "repeat_count":     1,
            "appearances":      [],
            "latest_reappear_price": None,
            "latest_reappear_date":  None,
            # 多日收益率
            "daily_returns":    {},
            "cumulative_pnl":   None,
            # 每日跟踪（由 verify_returns.py 填充）
            "daily_track":      [],
            "latest_price":     None,
            "latest_pnl":       None,
            "latest_trading_day": 0,
            "latest_date":      None,
            "completed":        False,
            "verdict":          None,
            "last_update":      None,
            # 文件级状态
            "verified":         False,
            "archived":         False,
        }
        new_record = init_daily_returns(new_record)

        if merge:
            merged_record, is_repeat = merge_signal(existing_signals, new_record, scan_date)

            if is_repeat:
                merged_count += 1
                orig_json_path = existing_signals[new_record["symbol"]]["json_path"]
                if orig_json_path not in files_to_update:
                    files_to_update[orig_json_path] = []
            else:
                new_count += 1
                new_signal_records.append(merged_record)

            existing_signals[new_record["symbol"]] = {
                "record":       merged_record,
                "scan_id":      existing_signals.get(new_record["symbol"], {}).get("scan_id", scan_id),
                "json_path":    existing_signals.get(new_record["symbol"], {}).get("json_path",
                                    os.path.join(SIGNALS_DIR, f"{scan_id}.json")),
                "first_seen":   existing_signals.get(new_record["symbol"], {}).get("first_seen", scan_date),
                "repeat_count": merged_record.get("repeat_count", 1),
                "appearances":  merged_record.get("appearances", []),
            }
        else:
            new_count += 1
            new_signal_records.append(new_record)

    # ══════════════════════════════════════════════════════════════
    # 回写：把合并后的记录更新到各自的原始扫描文件
    # ══════════════════════════════════════════════════════════════
    updated_files_count = 0

    for orig_json_path in files_to_update:
        if not os.path.exists(orig_json_path):
            continue

        with open(orig_json_path, "r", encoding="utf-8") as f:
            orig_data = json.load(f)

        orig_signals = orig_data.get("signals", [])
        updated_signals = []
        for orig_sig in orig_signals:
            sym = orig_sig.get("symbol")
            if sym and sym in existing_signals and existing_signals[sym]["json_path"] == orig_json_path:
                updated_signals.append(existing_signals[sym]["record"])
            else:
                updated_signals.append(orig_sig)

        orig_data["signals"] = updated_signals
        orig_data["meta"]["last_update"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        orig_data["meta"]["repeat_signal_count"] = orig_data["meta"].get("repeat_signal_count", 0) + len(
            [s for s in orig_signals if s.get("symbol") in files_to_update[orig_json_path]]
        )

        with open(orig_json_path, "w", encoding="utf-8") as f:
            json.dump(orig_data, f, ensure_ascii=False, indent=2)

        updated_files_count += 1
        print(f"🔄 已回写合并信号 → {os.path.basename(orig_json_path)}")

    # ══════════════════════════════════════════════════════════════
    # 保存本次新信号（只包含真正新出现的）
    # ══════════════════════════════════════════════════════════════
    if new_signal_records:
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump({
                "meta": {
                    "scan_id":            scan_id,
                    "scan_date":          scan_date,
                    "strategy":           strategy,
                    "total_signals":      len(new_signal_records),
                    "new_signals":        new_count,
                    "merged_signals":     merged_count,
                    "signal_expire_days": SIGNAL_EXPIRE_DAYS,
                    "verified":           False,
                    "fully_verified":     False,
                    "completed_count":    0,
                    "tracking_count":     len(new_signal_records),
                    "win_count":          0,
                    "loss_count":         0,
                    "win_rate":           0,
                    "last_update":        None,
                    "archived":           False,
                    "repeat_signal_count": 0,
                },
                "signals": new_signal_records
            }, f, ensure_ascii=False, indent=2)
    else:
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump({
                "meta": {
                    "scan_id": scan_id, "scan_date": scan_date,
                    "total_signals": 0, "new_signals": 0, "merged_signals": merged_count,
                    "signal_expire_days": SIGNAL_EXPIRE_DAYS,
                    "note": "本次扫描无新信号，重复信号已归属历史扫描文件",
                },
                "signals": []
            }, f, ensure_ascii=False, indent=2)

    # ══════════════════════════════════════════════════════════════
    # 更新 manifest
    # ══════════════════════════════════════════════════════════════
    manifest_path = os.path.join(SIGNALS_DIR, "manifest.json")
    if os.path.exists(manifest_path):
        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)
    else:
        manifest = {"scans": [], "archived_scans": []}

    # force 模式下先移除今日的旧条目，避免 manifest 重复
    manifest["scans"] = [
        s for s in manifest["scans"]
        if s.get("scan_id") != scan_id
    ]

    manifest["scans"].append({
        "scan_id":            scan_id,
        "scan_date":          scan_date,
        "strategy":           strategy,
        "total_signals":      len(new_signal_records),
        "new_signals":        new_count,
        "merged_signals":     merged_count,
        "signal_expire_days": SIGNAL_EXPIRE_DAYS,
        "verified":           False,
        "fully_verified":     False,
        "completed_count":    0,
        "tracking_count":     len(new_signal_records),
        "win_rate":           None,
        "last_update":        None,
        "json_file":          os.path.basename(json_path),
        "archived":           False,
    })

    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    # ══════════════════════════════════════════════════════════════
    # 输出统计
    # ══════════════════════════════════════════════════════════════
    print(f"\n{'='*60}")
    print(f"📊 信号统计:")
    print(f"   🆕 新信号          : {new_count} 只  → 写入本次扫描文件")
    print(f"   🔄 重复信号        : {merged_count} 只  → 回写至原始扫描文件（统计归属第一次扫描）")
    print(f"   📁 回写文件数      : {updated_files_count} 个")
    print(f"   ⏰ 信号有效期      : {SIGNAL_EXPIRE_DAYS} 天")
    if archived:
        print(f"   📦 已归档          : {len(archived)} 个过期信号文件")
    print(f"{'='*60}")
    print(f"✅ 保存完成!")
    print(f"   扫描ID   : {scan_id}")
    print(f"   新信号   : {json_path}")
    print(f"   清单     : {manifest_path}")
    print(f"   归档目录 : {ARCHIVE_DIR}")
    print(f"{'='*60}")
    print(f"\n💡 运行以下命令开始每日跟踪:")
    print(f"   python verify_returns.py --scan-id {scan_id}\n")
    print(f"📌 提示:")
    print(f"   - 重复信号已回写到第一次扫描文件，win_rate 统计在那里")
    print(f"   - 过期信号自动移动到 archive 目录")
    print(f"   - 每条信号的 appearances 字段记录所有出现历史\n")

    return json_path


# ══════════════════════════════════════════════════════════════════
# 归档管理命令
# ══════════════════════════════════════════════════════════════════

def list_archived_signals():
    ensure_dirs()
    manifest_path = os.path.join(SIGNALS_DIR, "manifest.json")
    if not os.path.exists(manifest_path):
        print("❌ 没有找到信号清单"); return

    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    archived_scans = manifest.get("archived_scans", [])
    if not archived_scans:
        print("📭 没有归档的信号"); return

    print(f"\n{'='*60}")
    print(f"📦 已归档信号列表 ({len(archived_scans)} 个)")
    print(f"{'='*60}")
    for scan in archived_scans:
        print(f"\n📄 {scan.get('json_file')}")
        print(f"   扫描ID  : {scan.get('scan_id')}")
        print(f"   扫描日期: {scan.get('scan_date')}")
        print(f"   策略    : {scan.get('strategy')}")
        print(f"   信号数  : {scan.get('total_signals')}")
        print(f"   归档日期: {scan.get('archive_date', '未知')}")
    print(f"\n📁 归档目录: {ARCHIVE_DIR}")


def restore_archive(scan_id: str = None):
    ensure_dirs()
    manifest_path = os.path.join(SIGNALS_DIR, "manifest.json")
    if not os.path.exists(manifest_path):
        print("❌ 没有找到信号清单"); return

    with open(manifest_path, "r", encoding="utf-8") as f:
        manifest = json.load(f)

    archived_scans = manifest.get("archived_scans", [])
    restored = []

    for scan in archived_scans:
        if scan_id and scan.get("scan_id") != scan_id:
            continue
        json_file    = scan.get("json_file")
        archive_path = os.path.join(ARCHIVE_DIR, json_file)
        target_path  = os.path.join(SIGNALS_DIR, json_file)
        if os.path.exists(archive_path):
            shutil.move(archive_path, target_path)
            print(f"🔄 恢复: {json_file}")
            restored.append(scan)

    restored_ids = {s.get("scan_id") for s in restored}
    manifest["archived_scans"] = [s for s in archived_scans if s.get("scan_id") not in restored_ids]
    for scan in restored:
        scan.pop("archived",      None)
        scan.pop("archive_date",  None)
        manifest["scans"].append(scan)

    manifest["last_restore"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    with open(manifest_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)

    if restored:
        print(f"\n✅ 已恢复 {len(restored)} 个信号文件")
    else:
        print(f"❌ 未找到指定的归档文件: {scan_id}")


# ══════════════════════════════════════════════════════════════════
# 入口
# ══════════════════════════════════════════════════════════════════

def main():
    parser = argparse.ArgumentParser(description="股票信号扫描 + 保存 v5.1")
    parser.add_argument("--strategy",     type=str,   default="all")
    parser.add_argument("--max-stocks",   type=int,   default=10000)
    parser.add_argument("--period",       type=str,   default="6mo")
    parser.add_argument("--delay",        type=float, default=0.3)
    parser.add_argument("--debug",        action="store_true", default=False)
    parser.add_argument("--no-merge",     action="store_true", default=False,
                        help="禁用信号合并，每次扫描独立创建新记录")
    parser.add_argument("--expire-days",  type=int,   default=15,
                        help="信号有效期天数（默认15天）")
    parser.add_argument("--force",        action="store_true", default=False,
                        help="强制覆盖今日已有信号文件（默认：今日文件存在则跳过）")
    parser.add_argument("--list-archived",action="store_true", help="列出所有已归档的信号")
    parser.add_argument("--restore",      type=str,   help="恢复归档的信号（指定scan_id）")
    parser.add_argument("--archive-only", action="store_true", help="仅执行归档，不扫描")
    args = parser.parse_args()

    global SIGNAL_EXPIRE_DAYS
    SIGNAL_EXPIRE_DAYS = args.expire_days

    if args.list_archived:
        list_archived_signals(); return
    if args.restore:
        restore_archive(args.restore); return
    if args.archive_only:
        archive_expired_signals(); return

    # ── 今日文件检测（非 force 模式下提前退出）───────────────────
    if not args.force:
        exists, today_path, today_scan_id = check_today_file_exists(args.strategy)
        if exists:
            print(f"\n⚠️  今日 [{args.strategy}] 信号文件已存在，跳过扫描")
            print(f"   文件路径 : {today_path}")
            print(f"   扫描ID   : {today_scan_id}")
            print(f"💡 如需重新扫描，请使用 --force 参数")
            return

    scanner    = StockScanner()
    strategies = [args.strategy] if args.strategy != "all" else ["all"]

    print(f"\n🚀 开始扫描...")
    print(f"📅 信号有效期: {SIGNAL_EXPIRE_DAYS} 天")
    print(f"📦 归档目录  : {ARCHIVE_DIR}")
    print(f"📂 股票池    : a_stock_top100 (固定)")

    results = scanner.scan(
        strategies=strategies,
        period=args.period,
        max_stocks=args.max_stocks,
        delay=args.delay,
        debug=args.debug,
    )

    if results.empty:
        print("❌ 未发现符合条件的股票，无需保存"); return

    print(f"\n📊 发现 {len(results)} 个信号，开始保存...")
    save_signal_list(results, args.strategy, merge=not args.no_merge, force=args.force)

    preview_cols = ["symbol", "strategy", "signal_price",
                    "stop_loss", "take_profit", "signal_strength"]
    available = [c for c in preview_cols if c in results.columns]
    print("\n📋 信号预览:")
    print(results[available].to_string(index=False))


if __name__ == "__main__":
    main()
