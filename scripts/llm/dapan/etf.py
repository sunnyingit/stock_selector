"""
ETF板块走势分析模块

读取 scripts/dapan/capital_raw_data/plates_data.json，
在 Python 侧预计算量能/趋势/相对强弱三因子，再调用大模型生成分析报告。

用法：
    from llm.dapan.etf import analyze_etf
    result = analyze_etf()                 # 分析最新数据
    result = analyze_etf_with_dapan()      # 联合大盘分析
"""

import json
import os
import statistics
import sys
from datetime import datetime
from typing import Optional

_SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _SCRIPTS_DIR)

from llm.model.deepseek import chat  # noqa: E402

# plates_data.json 由 scripts/dapan/etf.py 生成
DATA_DIR    = os.path.join(_SCRIPTS_DIR, "dapan", "capital_raw_data")
PLATES_FILE = os.path.join(DATA_DIR, "plates_data.json")
RESULTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "etf_results")


# ─────────────────────────────────────────────────────────────
# 提示词
# ─────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """你是一位专业的A股量化分析师。你的分析分为两个独立部分：
（一）**只通过沪深300系列ETF判断国家队（汇金等）的进场或撤退**；
（二）其他板块ETF做常规的板块热度与资金轮动分析，**不涉及国家队判断**。

---

### 第一部分：国家队判断（仅看沪深300系列）

国家队护盘几乎只用沪深300这类核心宽基ETF。数据中所有名称以"沪深300"开头的ETF
（华泰柏瑞/嘉实/华夏/南方/易方达等9只，跟踪同一指数）已聚合在 `hs300_aggregate` 字段。

**核心判断逻辑：**
> 量比 > 2.0  +  当日价格未下跌  →  国家队进场（主动买盘，放量护盘）
> 量比 > 2.0  +  当日价格下跌    →  国家队撤退（放量出货，卖盘为主）
> 量比 < 1.5                      →  国家队未见异动

**为什么用9只沪深300联动判断更可信：**
多只沪深300 ETF同时放量不跌，说明是系统性的大资金行为，单只可能是偶然。
`hs300_aggregate` 已统计：entry_count（进场只数）、exit_count（撤退只数）、
avg_vol_ratio（平均量比）、avg_today_pct（平均涨跌）、verdict（聚合结论）。

**聚合结论解读：**
- 强烈进场：过半沪深300 ETF放量且不跌，国家队明确进场
- 轻度进场：≥2只放量不跌，有进场迹象
- 强烈/轻度撤退：放量但价格下跌，国家队减仓
- 放量观察：量比1.5-2.0之间，尚未确认
- 未见异动：成交量正常，国家队未操作

---

### 第二部分：板块热度分析（沪深300之外的所有ETF）

对其他ETF（行业板块 + 上证50/创业板/科创50/中证1000等）做常规分析：
- 量比反映板块资金活跃度，>1.5 说明有资金关注
- alpha_5d（相对上证超额）>2% 为强势板块
- ma_signal 判断趋势：多头排列=强，空头排列=弱
**这部分不要使用"国家队"措辞，只谈板块热度、资金轮动、强弱。**

---

### 数据字段说明

`hs300_aggregate`：沪深300聚合（国家队判断专用）
  - verdict / confidence / entry_count / exit_count / avg_vol_ratio / avg_today_pct / members

`etf_signals` 每只ETF：
  - `volume_factor.vol_ratio`：量比（当日量 / 近20日均量）
  - `trend_factor.ret_5d` / `ma_signal`：5日收益、均线状态
  - `alpha_factor.alpha_5d`：相对上证超额收益（%）
  - `latest_pct_chg`：当日涨跌幅

---

### 输出格式

【A股ETF监测日报】{export_date}

━━ 核心结论 ━━
{第一句：国家队今日【强烈进场 / 轻度进场 / 撤退 / 未见异动】，基于沪深300聚合}
{第二句：当前市场最强板块主线}

━━ 国家队监测（沪深300系列）━━
聚合结论：{hs300_aggregate.verdict}（置信度{confidence}）
关键数据：{valid_count}只沪深300中，{entry_count}只进场信号、{exit_count}只撤退信号，
         平均量比{avg_vol_ratio}，平均涨跌{avg_today_pct}%
判断依据：{结合量比与价格方向，详细说明为什么是这个结论，2-3句}
跨基金一致性：{9只沪深300是否方向一致，越一致信号越强}

━━ 板块热度排行 ━━
按量比从高到低，列出量比>1.5的板块（不含沪深300系列）：
| 板块 | 量比 | 今日涨跌 | 5日超额 | 趋势 |
|------|------|---------|---------|------|
{每行一个板块}

━━ 主线板块详析 ━━
{对量比>2或alpha>3%的强势板块展开1-2句分析，识别资金主线}

━━ 资金轮动判断 ━━
{哪些板块在启动、哪些在退潮，资金流向}

━━ 操作参考 ━━
国家队跟随：{若沪深300确认进场→可跟随建仓宽基；撤退→减仓回避；无信号→看板块}
板块配置：{当前最值得关注的1-2个强势板块ETF}
关键跟踪：{明日重点观察指标}"""


# ─────────────────────────────────────────────────────────────
# 数据预处理：OHLCV → 三因子
# ─────────────────────────────────────────────────────────────

def _safe_float(v, default=0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _vol_ratio_at(data: list, idx: int) -> Optional[float]:
    """计算 data[idx] 当日量比 = 当日成交量 / 之前20个交易日均量（剔除0值）"""
    if idx < 1:
        return None
    today_vol = _safe_float(data[idx].get("vol"))
    prev = [_safe_float(r.get("vol")) for r in data[max(0, idx - 20):idx]]
    prev = [v for v in prev if v > 0]
    if not prev or today_vol <= 0:
        return None
    mv = statistics.mean(prev)
    return round(today_vol / mv, 3) if mv > 0 else None


def _ret_over(data: list, n: int) -> Optional[float]:
    """近 n 个交易日累计收益率（%）：(最新收盘 - n日前收盘) / n日前收盘"""
    if len(data) < n + 1:
        return None
    close_now = _safe_float(data[-1].get("close"))
    close_ago = _safe_float(data[-1 - n].get("close"))
    if close_ago <= 0:
        return None
    return round((close_now - close_ago) / close_ago * 100, 2)


def _compute_signals(plates_data: dict) -> dict:
    """
    从 plates_data.json 的原始 OHLCV 数据计算三因子信号。
    返回精简的 context dict 供 LLM 分析。
    """
    # 上证指数基准
    bench_records = sorted(
        plates_data.get("_benchmark", {}).get("data", []),
        key=lambda r: r["trade_date"],
    )

    # 上证近5日收益
    index_5d = None
    if len(bench_records) >= 6:
        p_now  = _safe_float(bench_records[-1].get("close"))
        p_5ago = _safe_float(bench_records[-6].get("close"))
        if p_5ago > 0:
            index_5d = round((p_now - p_5ago) / p_5ago * 100, 2)

    export_date = bench_records[-1]["trade_date"] if bench_records else datetime.today().strftime("%Y%m%d")

    signals = {}
    for name, info in plates_data.items():
        if name == "_benchmark":
            continue

        data = sorted(info.get("data", []), key=lambda r: r["trade_date"])
        if len(data) < 5:
            continue

        latest = data[-1]
        close_now = _safe_float(latest.get("close"))

        # ── 量能因子 ──
        vols = [_safe_float(r.get("vol")) for r in data[:-1]]
        recent_vols = [v for v in vols[-20:] if v > 0]  # 过滤 fund_nav 降级时的 0 值
        today_vol   = _safe_float(latest.get("vol"))

        if recent_vols and today_vol > 0:
            mean_vol  = statistics.mean(recent_vols)
            vol_ratio = round(today_vol / mean_vol, 3) if mean_vol > 0 else None
        else:
            mean_vol  = 0.0
            vol_ratio = None  # 无真实成交量数据（来自 fund_nav 降级）

        # 近N日量比趋势：每日量比取均值，看量能是放大还是萎缩
        n = len(data)
        daily_vr = [_vol_ratio_at(data, i) for i in range(max(1, n - 15), n)]
        def _avg_last(lst, k):
            vals = [v for v in lst[-k:] if v is not None]
            return round(statistics.mean(vals), 3) if vals else None
        vr_3d  = _avg_last(daily_vr, 3)
        vr_5d  = _avg_last(daily_vr, 5)
        vr_15d = _avg_last(daily_vr, 15)

        # 量比趋势：今日 vs 近5日均
        if vol_ratio is not None and vr_5d is not None:
            if   vol_ratio > vr_5d * 1.15: vol_trend = "放大"
            elif vol_ratio < vr_5d * 0.85: vol_trend = "萎缩"
            else:                          vol_trend = "平稳"
        else:
            vol_trend = "—"

        if vol_ratio is None:
            vol_signal = "无成交量数据"
        elif vol_ratio >= 3.0: vol_signal = "异常放量（国家队可能介入）"
        elif vol_ratio >= 2.0: vol_signal = "显著放量"
        elif vol_ratio >= 1.2: vol_signal = "温和放量"
        elif vol_ratio >= 0.8: vol_signal = "量能正常"
        else:                  vol_signal = "明显缩量"

        # ── 趋势因子（多周期收益）──
        ret_1d  = _safe_float(latest.get("pct_chg"))   # 今日涨跌
        ret_3d  = _ret_over(data, 3)
        ret_5d  = _ret_over(data, 5)
        ret_15d = _ret_over(data, 15)

        # 收益趋势：近5日日均涨速 vs 近15日日均涨速，判断动能加速/衰减
        pace_5d  = ret_5d / 5   if ret_5d  is not None else None
        pace_15d = ret_15d / 15 if ret_15d is not None else None
        if pace_5d is not None and pace_15d is not None:
            if   pace_5d > pace_15d + 0.1: ret_trend = "走强"   # 近期涨速快于长期
            elif pace_5d < pace_15d - 0.1: ret_trend = "走弱"   # 近期涨速慢于长期
            else:                          ret_trend = "平稳"
        else:
            ret_trend = "—"

        closes = [_safe_float(r.get("close")) for r in data]
        ma5  = round(statistics.mean(closes[-5:]),  3) if len(closes) >= 5  else None
        ma20 = round(statistics.mean(closes[-20:]), 3) if len(closes) >= 20 else None

        if ma5 and ma20:
            if close_now > ma5 > ma20:   ma_signal = "多头排列"
            elif close_now > ma5:         ma_signal = "价格站上MA5"
            elif close_now < ma5 < ma20:  ma_signal = "空头排列"
            else:                         ma_signal = "震荡整理"
        else:
            ma_signal = "数据不足"

        # ── 相对强弱因子 ──
        alpha_5d = round(ret_5d - index_5d, 2) if ret_5d is not None and index_5d is not None else None

        # ── 近5日明细 ──
        recent_5d = [
            {"date": r["trade_date"],
             "close": round(_safe_float(r.get("close")), 3),
             "pct_chg": _safe_float(r.get("pct_chg"))}
            for r in data[-5:]
        ]

        signals[name] = {
            "etf_code":       info.get("etf_code", ""),
            "latest_date":    latest["trade_date"],
            "latest_close":   round(close_now, 3),
            "latest_pct_chg": _safe_float(latest.get("pct_chg")),
            "volume_factor": {
                "vol_ratio":     vol_ratio,   # 今日量比
                "vol_ratio_3d":  vr_3d,       # 近3日均量比
                "vol_ratio_5d":  vr_5d,       # 近5日均量比
                "vol_ratio_15d": vr_15d,      # 近15日均量比
                "vol_trend":     vol_trend,   # 放大 / 平稳 / 萎缩
                "mean_20d_vol":  round(mean_vol, 0),
                "signal":        vol_signal,
            },
            "trend_factor": {
                "ret_1d":    ret_1d,          # 今日涨跌
                "ret_3d":    ret_3d,          # 近3日收益
                "ret_5d":    ret_5d,          # 近5日收益
                "ret_15d":   ret_15d,         # 近15日收益
                "ret_trend": ret_trend,       # 走强 / 平稳 / 走弱
                "ma5":       ma5,
                "ma20":      ma20,
                "ma_signal": ma_signal,
            },
            "alpha_factor": {
                "alpha_5d": alpha_5d,
                "index_5d": index_5d,
            },
            "recent_5d": recent_5d,
        }

    # ── 沪深300系列聚合（国家队判断的唯一依据）────────────────
    hs300 = {n: s for n, s in signals.items() if n.startswith("沪深300")}
    hs300_aggregate = _aggregate_hs300(hs300)

    return {
        "meta": {
            "export_date":  export_date,
            "etf_count":    len(signals),
            "data_source":  "Tushare Pro / ETF净值",
        },
        "benchmark": {
            "name":    "上证指数",
            "ret_5d":  index_5d,
            "latest":  bench_records[-1] if bench_records else {},
        },
        "hs300_aggregate": hs300_aggregate,
        "etf_signals": signals,
    }


def _aggregate_hs300(hs300: dict) -> dict:
    """
    聚合沪深300系列ETF，判断国家队进场/撤退。
    多只沪深300同时放量不跌 = 国家队进场信号更可信。
    """
    members = []
    for name, sig in hs300.items():
        vr  = (sig.get("volume_factor") or {}).get("vol_ratio")
        pct = sig.get("latest_pct_chg", 0.0)
        members.append({
            "name":      name,
            "etf_code":  sig.get("etf_code", ""),
            "vol_ratio": vr,
            "today_pct": pct,
        })

    valid = [m for m in members if m["vol_ratio"] is not None]
    total = len(valid)

    if total == 0:
        return {"verdict": "数据不足", "confidence": "低", "member_count": len(members),
                "valid_count": 0, "entry_count": 0, "exit_count": 0,
                "avg_vol_ratio": None, "avg_today_pct": None, "members": members}

    entry_count = sum(1 for m in valid if m["vol_ratio"] >= 2.0 and m["today_pct"] >= 0)
    exit_count  = sum(1 for m in valid if m["vol_ratio"] >= 2.0 and m["today_pct"] < 0)
    watch_count = sum(1 for m in valid if 1.5 <= m["vol_ratio"] < 2.0)
    avg_vr  = round(statistics.mean(m["vol_ratio"] for m in valid), 3)
    avg_pct = round(statistics.mean(m["today_pct"] for m in valid), 3)

    # 以占比判断（沪深300各只ETF跟踪同一指数，方向应一致）
    entry_ratio = entry_count / total
    exit_ratio  = exit_count / total

    if entry_ratio >= 0.5:
        verdict, confidence = "强烈进场", "高"
    elif entry_count >= 2:
        verdict, confidence = "轻度进场", "中"
    elif exit_ratio >= 0.5:
        verdict, confidence = "强烈撤退", "高"
    elif exit_count >= 2:
        verdict, confidence = "轻度撤退", "中"
    elif watch_count >= 2:
        verdict, confidence = "放量观察", "中"
    else:
        verdict, confidence = "未见异动", "低"

    return {
        "verdict":       verdict,
        "confidence":    confidence,
        "member_count":  len(members),
        "valid_count":   total,
        "entry_count":   entry_count,
        "exit_count":    exit_count,
        "watch_count":   watch_count,
        "avg_vol_ratio": avg_vr,
        "avg_today_pct": avg_pct,
        "members":       sorted(members, key=lambda m: (m["vol_ratio"] or 0), reverse=True),
    }


# ─────────────────────────────────────────────────────────────
# 数据加载（自动采集兜底）
# ─────────────────────────────────────────────────────────────

def _plates_latest_date(data: dict) -> str | None:
    """plates_data 里基准(上证)最新交易日。"""
    bench = (data.get("_benchmark", {}) or {}).get("data", [])
    if not bench:
        return None
    try:
        return max(str(r.get("trade_date", "")) for r in bench)
    except ValueError:
        return None


def _collect_plates() -> dict:
    """采集最新板块 ETF 数据并落盘。"""
    from dapan.etf import fetch_plates_data  # noqa: E402
    from dapan.diting import get_today        # noqa: E402
    target = get_today().strftime("%Y%m%d")
    data   = fetch_plates_data(target)
    os.makedirs(DATA_DIR, exist_ok=True)
    with open(PLATES_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"[ETF分析] 采集完成 → {PLATES_FILE}")
    return data


def ensure_fresh_plates() -> None:
    """供接口在分析前调用：确保 plates_data 是最新交易日（陈旧则采集）。"""
    try:
        _load_plates_data()
    except Exception as e:
        print(f"[ETF分析] ensure_fresh_plates 失败: {e}")


def _load_plates_data() -> dict:
    """加载 plates_data.json；不存在或陈旧（非最新交易日）则自动采集。"""
    from dapan.diting import get_today  # noqa: E402
    target = get_today().strftime("%Y%m%d")

    if not os.path.exists(PLATES_FILE):
        print("[ETF分析] 未找到 plates_data.json，自动采集...")
        try:
            return _collect_plates()
        except Exception as e:
            raise RuntimeError(f"ETF数据采集失败: {e}") from e

    with open(PLATES_FILE, "r", encoding="utf-8") as f:
        data = json.load(f)

    # 陈旧则重采（基准最新日期 < 目标交易日）
    latest = _plates_latest_date(data)
    if latest is None or latest < target:
        print(f"[ETF分析] plates_data 陈旧（当前 {latest}，目标 {target}），自动采集...")
        try:
            data = _collect_plates()
        except Exception as e:
            print(f"[ETF分析] 自动采集失败（用现有数据）: {e}")
    return data


# ─────────────────────────────────────────────────────────────
# 保存结果
# ─────────────────────────────────────────────────────────────

def _save(trade_date: str, analysis: str, context: dict) -> str:
    os.makedirs(RESULTS_DIR, exist_ok=True)
    ts   = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(RESULTS_DIR, f"etf_{trade_date}_{ts}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"trade_date": trade_date, "generated_at": datetime.now().isoformat(),
                   "analysis": analysis, "raw_context": context},
                  f, ensure_ascii=False, indent=2)
    print(f"✓ ETF分析结果已保存: {path}")
    return path


# ─────────────────────────────────────────────────────────────
# 主入口
# ─────────────────────────────────────────────────────────────

def analyze_etf() -> dict:
    """ETF板块走势分析入口。"""
    plates_data = _load_plates_data()
    context     = _compute_signals(plates_data)
    trade_date  = context["meta"]["export_date"]
    etf_count   = context["meta"]["etf_count"]

    print(f"\n[ETF分析] 数据日期: {trade_date}，共 {etf_count} 只ETF，调用大模型分析...")

    analysis = chat(
        prompt=(
            f"以下是 {trade_date} 的A股关键板块ETF走势数据（已预计算三因子），请开始分析：\n\n"
            f"{json.dumps(context, ensure_ascii=False, indent=2)}"
        ),
        system=SYSTEM_PROMPT,
    )

    save_path = _save(trade_date, analysis, context)

    print(f"\n{'='*60}")
    print(analysis)
    print(f"{'='*60}\n")

    return {"trade_date": trade_date, "analysis": analysis,
            "raw_context": context, "save_path": save_path}


# ─────────────────────────────────────────────────────────────
# 联合分析（大盘 + ETF）
# ─────────────────────────────────────────────────────────────

def analyze_etf_with_dapan() -> dict:
    """联合分析：大盘资金格局 + ETF板块走势，双重视角互相印证。"""
    from llm.dapan.diting import _find_context_file  # noqa: E402

    dapan_path, dapan_date = _find_context_file(None)
    with open(dapan_path, "r", encoding="utf-8") as f:
        dapan_ctx = json.load(f)

    plates_data = _load_plates_data()
    etf_ctx     = _compute_signals(plates_data)
    trade_date  = dapan_date
    combined    = {"dapan": dapan_ctx, "etf": etf_ctx}

    COMBINED_PROMPT = SYSTEM_PROMPT + """

---

### 联合分析补充规则

你同时拿到了大盘资金数据（dapan）和ETF板块数据（etf），请在末尾补充：

━━ 大盘 × 板块 联合研判 ━━
- 大盘偏多 + 主线板块放量上涨 → 顺势布局，重仓主线
- 大盘中性 + 个别板块放量    → 结构性机会，聚焦主线
- 大盘偏空 + 宽基ETF放量抗跌 → 可能有资金护盘，轻仓观察
- 大盘偏空 + 全线缩量        → 等待，不急入场"""

    print(f"\n[联合分析] 大盘({dapan_date}) + ETF，调用大模型...")

    analysis = chat(
        prompt=(
            f"以下是 {trade_date} 的A股大盘资金数据和ETF板块走势数据，请进行联合分析：\n\n"
            f"{json.dumps(combined, ensure_ascii=False, indent=2)}"
        ),
        system=COMBINED_PROMPT,
    )

    os.makedirs(RESULTS_DIR, exist_ok=True)
    ts   = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(RESULTS_DIR, f"etf_combined_{trade_date}_{ts}.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump({"trade_date": trade_date, "generated_at": datetime.now().isoformat(),
                   "analysis": analysis, "raw_context": combined},
                  f, ensure_ascii=False, indent=2)

    print(f"✓ 联合分析结果已保存: {path}")
    print(f"\n{'='*60}")
    print(analysis)
    print(f"{'='*60}\n")

    return {"trade_date": trade_date, "analysis": analysis,
            "raw_context": combined, "save_path": path}


if __name__ == "__main__":
    import sys as _sys
    mode = _sys.argv[1] if len(_sys.argv) > 1 else "etf"
    if mode == "combined":
        analyze_etf_with_dapan()
    else:
        analyze_etf()
