#!/usr/bin/env python3
"""
AI 批量诊断脚本 v2.0

verify_signals.py 执行后调用，对本次扫描到的股票列表逐一运行 AI 分析，
获取综合诊断结论并输出汇总报告（JSON + 控制台摘要）。

用法（在 scripts/stock_picker/ 目录下运行）：
  python ai_batch_analyze.py                          # 分析最新扫描批次的股票
  python ai_batch_analyze.py --all                    # 分析所有批次的股票（去重）
  python ai_batch_analyze.py --scan-id scan_xxx       # 指定批次
  python ai_batch_analyze.py --modules fund fin       # 指定分析模块（默认仅 fund）
  python ai_batch_analyze.py --delay 2.0              # 模块间调用间隔秒数，默认 1.5
  python ai_batch_analyze.py --workers 3              # 并发进程数，默认 3
  python ai_batch_analyze.py --force                  # 忽略缓存，强制重新分析

可用模块：
  fund  公司基本面分析（非财务维度），输出 看好 / 中性 / 谨慎 结论
  fin   财务报表 AI 分析，含目标价区间和估值判断
  flow  主力资金流分析
  news  新闻舆情分析
  ind   产业链 & 行业分析
"""

import argparse
import glob
import json
import os
import sys
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime
from typing import Optional

# ── 路径设置：scripts/stock_picker/ → scripts/ ────────────────────────────────
_SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _SCRIPTS_DIR)

from llm.stock.base_analysis import (                               # noqa: E402
    analyze_company_fundamental, RESULTS_DIR as FUND_DIR,
)
from llm.stock.financial_analysis import (                          # noqa: E402
    analyze_financial_ai, RESULTS_DIR as FIN_DIR,
)
from llm.stock.money_flow_analysis import (                         # noqa: E402
    analyze_moneyflow_ai, RESULTS_DIR as FLOW_DIR,
)
from llm.stock.news_analysis import (                               # noqa: E402
    analyze_news_ai, RESULTS_DIR as NEWS_DIR,
)
from llm.stock.industry_analysis import (                           # noqa: E402
    analyze_industry_ai, RESULTS_DIR as IND_DIR,
)

SIGNALS_DIR = "signal_lists"
DIAG_DIR    = "ai_diagnoses"

ALL_MODULES = ["fund", "fin", "flow", "news", "ind"]

# 各模块缓存有效期（秒），在此时间内命中缓存则跳过重新分析；0 表示始终重新分析
_CACHE_TTL: dict[str, int] = {
    "fund": 6 * 3600,
    "fin":  6 * 3600,
    "flow": 6 * 3600,
    "news": 1 * 3600,
    "ind":  6 * 3600,
}

# 各模块缓存目录及文件名后缀（与 server.py 保持一致）
_CACHE_META: dict[str, tuple[str, str]] = {
    "fund": (FUND_DIR,  "fundamental"),
    "fin":  (FIN_DIR,   "ai_financial"),
    "flow": (FLOW_DIR,  "ai_moneyflow"),
    "news": (NEWS_DIR,  "news_analysis"),
    "ind":  (IND_DIR,   "industry"),
}


# ── 缓存辅助 ──────────────────────────────────────────────────────────────────

def _cache_age(module: str, ts_code: str) -> Optional[float]:
    """返回该模块最新缓存文件距今的秒数；无缓存返回 None"""
    results_dir, suffix = _CACHE_META[module]
    code = ts_code.replace(".", "")
    files = sorted(
        glob.glob(os.path.join(results_dir, f"{code}_{suffix}_*.json")),
        reverse=True,
    )
    if not files:
        return None
    return time.time() - os.path.getmtime(files[0])


def _should_skip(module: str, ts_code: str, force: bool) -> bool:
    if force:
        return False
    ttl = _CACHE_TTL.get(module, 0)
    if ttl <= 0:
        return False
    age = _cache_age(module, ts_code)
    return age is not None and age < ttl


def _read_cached_conclusion(module: str, ts_code: str) -> dict:
    """从已有缓存文件中提取结论，并 touch 文件以重置 server 端的 TTL 计时"""
    results_dir, suffix = _CACHE_META[module]
    code = ts_code.replace(".", "")
    files = sorted(
        glob.glob(os.path.join(results_dir, f"{code}_{suffix}_*.json")),
        reverse=True,
    )
    if not files:
        return {"status": "cached"}
    try:
        with open(files[0], "r", encoding="utf-8") as f:
            data = json.load(f)
        # touch 文件，让 server 的 TTL 从现在重新计算，避免二次调 LLM
        os.utime(files[0], None)
        conclusion = _extract_conclusion(module, data)
        conclusion["status"] = "cached"
        return conclusion
    except Exception:
        return {"status": "cached"}


# ── 运行单个模块 ──────────────────────────────────────────────────────────────

def _run_module(module: str, ts_code: str, stock_name: str) -> dict:
    try:
        if module == "fund":
            return analyze_company_fundamental(ts_code)
        if module == "fin":
            return analyze_financial_ai(ts_code, print_report=False)
        if module == "flow":
            return analyze_moneyflow_ai(ts_code)
        if module == "news":
            return analyze_news_ai(ts_code=ts_code, stock_name=stock_name)
        if module == "ind":
            return analyze_industry_ai(ts_code)
        return {"error": f"未知模块: {module}"}
    except Exception as exc:
        return {"error": str(exc)}


# ── 提炼关键结论 ──────────────────────────────────────────────────────────────

def _extract_conclusion(module: str, result: dict) -> dict:
    if "error" in result:
        return {"status": "error", "detail": result["error"]}

    ai = result.get("ai_analysis", result)

    if module == "fund":
        ca = ai.get("comprehensive_assessment", {})
        return {
            "status":                "ok",
            "investment_suggestion": ca.get("investment_suggestion", "—"),
            "overall_health":        ca.get("overall_health",        "—"),
            "top_advantages":        ca.get("top_advantages",        []),
            "top_risks":             ca.get("top_risks",             []),
            "suggestion_basis":      ca.get("suggestion_basis",      ""),
        }

    if module == "fin":
        val  = ai.get("valuation", {})
        tp   = val.get("target_price_range", {})
        sugg = ai.get("investment_suggestion", {})
        return {
            "status":            "ok",
            "overall_rating":    ai.get("overall_rating", "—"),
            "action":            sugg.get("action", "—"),
            "target_price_low":  tp.get("low"),
            "target_price_high": tp.get("high"),
            "safety_margin":     val.get("safety_margin", "—"),
        }

    if module == "flow":
        return {
            "status":     "ok",
            "rating":     ai.get("overall_rating", ai.get("rating", "—")),
            "summary":    ai.get("summary",  ""),
            "risk_level": (ai.get("risk_assessment") or {}).get("risk_level", "—"),
        }

    if module == "news":
        return {
            "status":    "ok",
            "sentiment": ai.get("sentiment", ai.get("overall_sentiment", "—")),
            "summary":   ai.get("sentiment_basis", ai.get("summary", "")),
        }

    if module == "ind":
        ov = (
            ai.get("overall_assessment")
            or ai.get("comprehensive_assessment")
            or {}
        )
        return {
            "status":     "ok",
            "suggestion": ov.get("investment_suggestion", "—"),
            "summary":    ov.get("summary", ov.get("suggestion_basis", "")),
        }

    return {"status": "ok"}


def _conclusion_label(module: str, conclusion: dict) -> str:
    """生成单行打印摘要"""
    if conclusion["status"] == "error":
        return f"❌ {conclusion['detail'][:60]}"
    if conclusion["status"] == "cached":
        return "⚡ 缓存命中"
    if module == "fund":
        return conclusion.get("investment_suggestion", "—")
    if module == "fin":
        return conclusion.get("overall_rating", conclusion.get("action", "—"))
    if module == "flow":
        return conclusion.get("rating", "—")
    if module == "news":
        return conclusion.get("sentiment", "—")
    if module == "ind":
        return conclusion.get("suggestion", "—")
    return "ok"


# ── 信号列表读取 ──────────────────────────────────────────────────────────────

def _load_manifest() -> list:
    path = os.path.join(SIGNALS_DIR, "manifest.json")
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f).get("scans", [])


def _load_signals(scan_meta: dict) -> list:
    json_file = os.path.join(SIGNALS_DIR, scan_meta["json_file"])
    if not os.path.exists(json_file):
        return []
    with open(json_file, "r", encoding="utf-8") as f:
        return json.load(f).get("signals", [])


def _collect_stocks(scan_metas: list) -> list:
    """
    从扫描批次中收集股票，去重（同一 ts_code 只保留首次出现的那条）。
    返回 [{"ts_code", "stock_name", "strategy", "latest_pnl", "scan_date"}, ...]
    """
    seen: set[str] = set()
    stocks = []
    for meta in scan_metas:
        for sig in _load_signals(meta):
            ts_code = sig.get("symbol", "").replace(".SS", ".SH").strip()
            if not ts_code or ts_code in seen:
                continue
            seen.add(ts_code)
            stocks.append({
                "ts_code":    ts_code,
                "stock_name": sig.get("stock_name", ""),
                "strategy":   sig.get("strategy",   ""),
                "latest_pnl": sig.get("latest_pnl"),
                "scan_date":  sig.get("scan_date",  ""),
            })
    return stocks


# ── 主分析流程 ────────────────────────────────────────────────────────────────

def _analyze_stock_worker(args: tuple) -> tuple[dict, list[str]]:
    """
    子进程工作函数（顶层，可 pickle）。
    返回 (result_dict, log_lines)，主进程负责打印和写文件。
    """
    stock, modules, force, delay = args
    ts_code    = stock["ts_code"]
    stock_name = stock["stock_name"] or ts_code
    logs: list[str] = []

    analyses: dict[str, dict] = {}
    for j, module in enumerate(modules):
        if _should_skip(module, ts_code, force):
            age     = _cache_age(module, ts_code)
            minutes = int(age // 60) if age is not None else 0
            conclusion = _read_cached_conclusion(module, ts_code)
            label = _conclusion_label(module, conclusion)
            logs.append(f"  [{module}] ⚡ 缓存命中（{minutes}分钟前）  {label}")
            analyses[module] = conclusion
        else:
            t0 = time.time()
            try:
                raw = _run_module(module, ts_code, stock_name)
                conclusion = _extract_conclusion(module, raw)
            except Exception as exc:
                conclusion = {"status": "error", "detail": str(exc)}
            elapsed = time.time() - t0
            label = _conclusion_label(module, conclusion)
            logs.append(f"  [{module}] ✓ ({elapsed:.1f}s)  {label}")
            analyses[module] = conclusion

        if delay > 0 and j < len(modules) - 1:
            time.sleep(delay)

    result = {
        **stock,
        "analyses":    analyses,
        "analyzed_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    }
    return result, logs


def _flush_latest(results: list, scan_ids: list) -> None:
    """
    更新 latest.json：并集累积——保留历史股票，更新/新增本次运行的股票。
    这样分批/分日分析时不会把之前的结果覆盖掉（如先 0619 再 0622）。
    """
    os.makedirs(DIAG_DIR, exist_ok=True)
    latest_path = os.path.join(DIAG_DIR, "latest.json")

    # 读取现有数据：保留完整 stock 记录 + 按 ts_code 建索引
    prev_stocks: dict[str, dict] = {}
    prev_scan_ids: list = []
    if os.path.exists(latest_path):
        try:
            with open(latest_path, "r", encoding="utf-8") as f:
                prev = json.load(f)
            for s in prev.get("stocks", []):
                prev_stocks[s["ts_code"]] = s
            prev_scan_ids = prev.get("scan_ids", []) or []
        except Exception:
            pass

    # 本次结果：合并本地缓存补全所有模块，再用本次结论覆盖同名字段
    for r in results:
        base = {**(prev_stocks.get(r["ts_code"], {}).get("analyses", {}))}
        for mod in _CACHE_META:
            if mod not in r["analyses"] and mod not in base:
                cc = _read_cached_conclusion(mod, r["ts_code"])
                if len(cc) > 1:
                    base[mod] = cc
        merged_analyses = {**base, **r["analyses"]}
        prev_stocks[r["ts_code"]] = {**r, "analyses": merged_analyses}

    all_stocks = list(prev_stocks.values())
    all_scan_ids = list(dict.fromkeys(prev_scan_ids + scan_ids))  # 去重保序

    with open(latest_path, "w", encoding="utf-8") as f:
        json.dump({
            "generated_at": datetime.now().isoformat(),
            "scan_ids":     all_scan_ids,
            "total":        len(all_stocks),
            "stocks":       all_stocks,
        }, f, ensure_ascii=False, indent=2)


def _already_diagnosed(modules: list) -> set:
    """返回 latest.json 中已完成全部所需模块诊断的 ts_code 集合。"""
    latest_path = os.path.join(DIAG_DIR, "latest.json")
    done: set = set()
    if not os.path.exists(latest_path):
        return done
    try:
        with open(latest_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        for s in data.get("stocks", []):
            an = s.get("analyses", {})
            # 所有请求的模块都有有效结论（status 非 error）才算"已诊断"
            if all((an.get(m) or {}).get("status") in ("ok", "cached") for m in modules):
                done.add(s["ts_code"])
    except Exception:
        pass
    return done


def batch_analyze(
    scan_metas: list,
    modules: list,
    delay: float = 1.5,
    force: bool = False,
    workers: int = 3,
    only_new: bool = False,
) -> list:
    scan_ids = [s["scan_id"] for s in scan_metas]
    stocks   = _collect_stocks(scan_metas)
    if not stocks:
        print("⚠️  没有找到需要分析的股票")
        return []

    # --only-new：跳过已诊断过的股票，AI 结论在跟踪期内冻结不变
    if only_new:
        done = _already_diagnosed(modules)
        before = len(stocks)
        stocks = [s for s in stocks if s["ts_code"] not in done]
        skipped = before - len(stocks)
        print(f"\n[only-new] 跳过 {skipped} 只已诊断股票，仅分析 {len(stocks)} 只新股票")
        if not stocks:
            print("✓ 无新增股票需要诊断，AI 分析结果保持不变")
            return []

    print(f"\n{'='*70}")
    print(f"🤖 AI 批量诊断  共 {len(stocks)} 只股票  模块: {' + '.join(modules)}  并发: {workers}")
    print(f"{'='*70}")

    results: list[dict | None] = [None] * len(stocks)
    done = 0

    args_list = [(stock, modules, force, delay) for stock in stocks]

    with ProcessPoolExecutor(max_workers=workers) as executor:
        future_to_idx = {
            executor.submit(_analyze_stock_worker, args): i
            for i, args in enumerate(args_list)
        }
        for future in as_completed(future_to_idx):
            i     = future_to_idx[future]
            stock = stocks[i]
            done += 1
            try:
                result, logs = future.result()
                results[i]   = result
                pnl = stock["latest_pnl"]
                print(f"\n[{done}/{len(stocks)}] {stock['ts_code']} {stock['stock_name']}"
                      f"  盈亏:{f'{pnl:+.2%}' if pnl is not None else 'N/A'}")
                for line in logs:
                    print(line)
            except Exception as exc:
                print(f"\n[{done}/{len(stocks)}] {stock['ts_code']} ✗ 失败: {exc}")

            # 主进程写文件，无竞争
            completed = [r for r in results if r is not None]
            _flush_latest(completed, scan_ids)

    return [r for r in results if r is not None]


# ── 输出 ──────────────────────────────────────────────────────────────────────

def save_summary(results: list, scan_ids: list) -> str:
    """写带时间戳的归档文件；latest.json 已由 _flush_latest 实时维护"""
    os.makedirs(DIAG_DIR, exist_ok=True)
    ts   = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(DIAG_DIR, f"ai_diagnosis_{ts}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({
            "generated_at": datetime.now().isoformat(),
            "scan_ids":     scan_ids,
            "total":        len(results),
            "stocks":       results,
        }, f, ensure_ascii=False, indent=2)
    return path


def print_summary(results: list) -> None:
    if not results:
        return

    print(f"\n{'='*70}")
    print("📊 AI 诊断汇总")
    print(f"{'='*70}")

    suggestion_icon = {"看好": "🟢", "中性": "⚪", "谨慎": "🔴"}

    for r in results:
        fund   = r["analyses"].get("fund", {})
        sug    = fund.get("investment_suggestion", "—")
        icon   = suggestion_icon.get(sug, "❓")
        pnl    = r["latest_pnl"]
        pnl_s  = f"{pnl:+.2%}" if pnl is not None else "N/A"
        print(f"  {icon} {r['ts_code']:12s} {r['stock_name']:<10s} 盈亏:{pnl_s:>8}  AI:{sug}")

        adv  = fund.get("top_advantages", [])
        risk = fund.get("top_risks",      [])
        if adv:
            print(f"       优势: {adv[0]}")
        if risk:
            print(f"       风险: {risk[0]}")

    # 统计
    counts: dict[str, int] = {}
    for r in results:
        s = r["analyses"].get("fund", {}).get("investment_suggestion", "—")
        counts[s] = counts.get(s, 0) + 1

    total = len(results)
    print(f"\n  合计 {total} 只  "
          f"🟢 看好 {counts.get('看好',0)}  "
          f"⚪ 中性 {counts.get('中性',0)}  "
          f"🔴 谨慎 {counts.get('谨慎',0)}")


# ── CLI ───────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="AI 批量诊断 v1.0")
    parser.add_argument("--scan-id",  type=str,   default=None,
                        help="指定扫描批次 ID（默认取最新批次）")
    parser.add_argument("--all",      action="store_true",
                        help="分析所有批次的股票（去重）")
    parser.add_argument("--modules",  nargs="+",  default=["fund"],
                        choices=ALL_MODULES, metavar="MODULE",
                        help=f"分析模块，可多选，默认 fund。可选: {ALL_MODULES}")
    parser.add_argument("--delay",    type=float, default=1.5,
                        help="模块间调用间隔秒数（默认 1.5）")
    parser.add_argument("--workers",  type=int,   default=3,
                        help="并发进程数（默认 3）")
    parser.add_argument("--force",    action="store_true",
                        help="忽略缓存，强制重新分析")
    parser.add_argument("--only-new", action="store_true",
                        help="只分析 latest.json 中尚无诊断的新股票，已诊断的冻结不变")
    args = parser.parse_args()

    scans = _load_manifest()
    if not scans:
        print("❌ 未找到信号清单，请先运行 verify_signals.py")
        return

    if args.all:
        scan_metas = scans
    elif args.scan_id:
        scan_metas = [s for s in scans if s["scan_id"] == args.scan_id]
        if not scan_metas:
            print(f"❌ 未找到 scan_id={args.scan_id}")
            return
    else:
        scan_metas = [scans[-1]]

    scan_ids = [s["scan_id"] for s in scan_metas]
    print(f"📂 扫描批次: {', '.join(scan_ids)}")

    results = batch_analyze(scan_metas, args.modules, delay=args.delay,
                            force=args.force, workers=args.workers, only_new=args.only_new)
    if not results:
        return

    print_summary(results)

    # save_summary 只写带时间戳的归档文件；latest.json 在分析过程中已实时更新
    path = save_summary(results, scan_ids)
    print(f"\n  📁 归档报告: {path}")


if __name__ == "__main__":
    main()
