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

SYSTEM_PROMPT = """你是一位专业的A股量化分析师，擅长通过ETF资金行为判断市场热点轮动和资金动向。

我提供了一份A股关键板块ETF的走势预处理数据（JSON格式），其中每只ETF已计算好以下因子：
- **量能因子**（volume_factor）：当日成交量 / 近20日均量，量比越高说明资金越活跃
- **趋势因子**（trend_factor）：5日收益率，以及价格与MA5/MA20的相对位置
- **相对强弱因子**（alpha_factor）：ETF近5日收益 - 上证指数近5日收益，正值代表跑赢大盘

---

### 量能解读规则

| 量比区间 | 含义 |
|---------|------|
| < 0.8   | 明显缩量，市场冷淡 |
| 0.8–1.2 | 量能正常 |
| 1.2–2.0 | 温和放量，资金关注 |
| 2.0–3.0 | 显著放量，可能有大资金介入 |
| > 3.0   | 异常放量，主力动向明显 |

### 走势解读规则

- MA5 / MA20 位置：price > MA5 > MA20 = 标准多头排列
- 5日收益：反映最近一周的主线方向
- alpha > 2%：明显跑赢大盘，属于强势板块

### 分析重点

1. **板块热度排序**：按量比或alpha从高到低排列，识别主线方向
2. **宽基走势**：沪深300、上证50最能反映系统性风险偏好
3. **联动判断**：多板块同步放量 vs 单板块独立放量，判断是主线还是轮动
4. **空间判断**：结合MA均线位置，判断是启动阶段还是高位压制

---

### 输出格式

【A股板块ETF走势日报】{export_date}

━━ 核心结论 ━━
{一句话：当前市场最强主线，以及资金热度总体判断}

━━ 板块热度总览 ━━
按量比从高到低，遍历全部ETF，输出完整表格：
| 板块 | ETF代码 | 量比 | 5日收益 | 相对大盘超额 | MA位置 | 热度评级 |
|------|---------|------|---------|-------------|--------|---------|
{每行一个板块，热度评级：🔥极热 / ⬆强势 / ➡正常 / ⬇偏弱}

━━ 主线板块详析 ━━
{仅对量比 > 1.5 或 alpha > 2% 的板块展开分析，其余简略}

【{板块名}】量比{X.X} | 5日{+X.X%} | 超额{+X.X%}
  量能：{放量/缩量描述，以及对比历史的判断}
  走势：{MA均线位置，短期趋势方向}
  超额：{相对大盘的超额收益，判断是否有主力资金介入}
  小结：{1-2句操作参考}

━━ 宽基信号 ━━
{分析沪深300/上证50/创业板指的走势，判断系统性机会还是结构性行情}

━━ 资金轮动判断 ━━
{哪些板块在启动，哪些在退潮，资金从哪流向哪}

━━ 操作参考 ━━
关注标的：{当前最值得关注的1-2个板块ETF}
回避标的：{量能萎缩或跌破均线的弱势板块}
关键跟踪：{明日需重点观察的指标}"""


# ─────────────────────────────────────────────────────────────
# 数据预处理：OHLCV → 三因子
# ─────────────────────────────────────────────────────────────

def _safe_float(v, default=0.0) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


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

        if vol_ratio is None:
            vol_signal = "无成交量数据"
        elif vol_ratio >= 3.0: vol_signal = "异常放量（国家队可能介入）"
        elif vol_ratio >= 2.0: vol_signal = "显著放量"
        elif vol_ratio >= 1.2: vol_signal = "温和放量"
        elif vol_ratio >= 0.8: vol_signal = "量能正常"
        else:                  vol_signal = "明显缩量"

        # ── 趋势因子 ──
        close_5ago = _safe_float(data[-6].get("close")) if len(data) >= 6 else 0.0
        ret_5d = round((close_now - close_5ago) / close_5ago * 100, 2) if close_5ago > 0 else None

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
                "vol_ratio":    vol_ratio,
                "mean_20d_vol": round(mean_vol, 0),
                "signal":       vol_signal,
            },
            "trend_factor": {
                "ret_5d":    ret_5d,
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
        "etf_signals": signals,
    }


# ─────────────────────────────────────────────────────────────
# 数据加载（自动采集兜底）
# ─────────────────────────────────────────────────────────────

def _load_plates_data() -> dict:
    """加载 plates_data.json；文件不存在时自动调用 dapan/etf.py 采集。"""
    if not os.path.exists(PLATES_FILE):
        print("[ETF分析] 未找到 plates_data.json，自动采集数据...")
        try:
            from dapan.etf import fetch_plates_data  # noqa: E402
            today = datetime.today().strftime("%Y%m%d")
            data  = fetch_plates_data(today)
            os.makedirs(DATA_DIR, exist_ok=True)
            with open(PLATES_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            print(f"[ETF分析] 采集完成，已保存至 {PLATES_FILE}")
        except Exception as e:
            raise RuntimeError(f"ETF数据采集失败: {e}") from e

    with open(PLATES_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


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
