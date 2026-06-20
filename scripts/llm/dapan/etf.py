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

SYSTEM_PROMPT = """你是一位专业的A股量化分析师，核心任务是通过ETF成交量行为，判断国家队（汇金、中央汇金、国家队基金）是否正在进场护盘或撤退。

---

### 国家队判断核心逻辑（必须严格遵守）

**国家队进场的关键信号组合：**
> 量比 > 2.0  +  当日价格未下跌（收盘价 ≥ 前日收盘或涨幅为正）

原理：国家队通过二级市场大量买入ETF，会推高成交量远超平日均值。
当放量（量比高）的同时价格没跌甚至上涨，说明是主动买盘而非恐慌抛售。

**国家队撤退/减仓的信号：**
> 量比 > 2.0  +  当日价格下跌（大幅跌且放量）  →  卖盘为主，国家队可能在出货

**无操作（观望）的信号：**
> 量比 < 1.2  或  成交量持续萎缩  →  国家队未介入，市场自然运行

**重点监控优先级（按重要性排序）：**
1. **沪深300 ETF（510300.SH）**——国家队最常用的护盘工具，信号最权威
2. **上证50 ETF（510050.SH）**——次核心，配合沪深300同步放量信号更强
3. 其他宽基（创业板/科创50/中证1000）——辅助判断资金结构
4. 行业ETF——反映行业轮动，国家队通常不在行业ETF护盘

**联动增强规则：**
- 沪深300 + 上证50 **同时**量比 > 2.0 且价格不跌 → 强烈进场信号
- 只有一只满足 → 一般信号，需再观察
- 宽基ETF量比高但行业ETF量比正常 → 系统性护盘
- 行业ETF量比高但宽基正常 → 结构性热点，非国家队护盘

---

### 量比判断标准

| 量比 | 含义 |
|------|------|
| < 0.8 | 明显缩量，国家队未动 |
| 0.8–1.5 | 正常区间，无特殊信号 |
| 1.5–2.0 | 轻度放量，值得关注 |
| 2.0–3.0 | 显著放量，结合价格方向判断国家队 |
| > 3.0 | 异常放量，国家队几乎可以确认介入或撤出 |

---

### 数据字段说明

每只ETF预计算了以下字段：
- `volume_factor.vol_ratio`：量比（当日量 / 近20日均量）
- `volume_factor.signal`：量能信号文字
- `trend_factor.ret_5d`：近5日价格收益率（%）
- `trend_factor.ma5` / `ma20`：5日/20日均价
- `trend_factor.ma_signal`：均线多空排列状态
- `alpha_factor.alpha_5d`：ETF近5日超额收益 vs 上证指数（%）
- `latest_pct_chg`：当日涨跌幅（关键！用于判断放量方向）
- `recent_5d`：近5日每日收盘价和涨跌幅

---

### 输出格式

【A股ETF国家队监测日报】{export_date}

━━ 核心结论 ━━
{直接给出结论：国家队今日【进场护盘 / 撤退减仓 / 未见操作】}
{一句话说明核心依据：哪只ETF、量比多少、价格方向如何}

━━ 沪深300 重点分析 ━━
ETF代码：510300.SH  量比：{X.X}  今日涨跌：{+X.X%}
国家队信号：{🔴进场 / 🟢撤退 / ⚪无信号}
判断依据：{量比 + 价格方向的组合分析，1-2句}
MA位置：{价格与MA5/MA20的相对位置，判断趋势}

━━ 上证50 辅助验证 ━━
ETF代码：510050.SH  量比：{X.X}  今日涨跌：{+X.X%}
国家队信号：{🔴进场 / 🟢撤退 / ⚪无信号}
与沪深300联动：{一致 / 分化，说明联动判断}

━━ 其他宽基总览 ━━
| 板块 | 量比 | 今日涨跌 | 信号 |
|------|------|---------|------|
{遍历创业板指/科创50/中证1000等宽基ETF}

━━ 行业ETF热点 ━━
{按量比降序，列出量比>1.5的行业板块，说明哪些行业有资金介入}
{量比正常的行业简略一行带过}

━━ 综合研判 ━━
国家队操作评级：{强烈进场 / 轻度进场 / 观望 / 轻度撤退 / 强烈撤退}
置信度：{高/中/低}（基于沪深300+上证50联动程度判断）
置信度说明：{数据完整性和信号一致性说明}

━━ 操作参考 ━━
建议：{跟随建仓宽基ETF / 持有观察 / 减仓等待 / 回避风险}
关键跟踪：{明日重点观察指标，如"沪深300量比是否持续>2"等}"""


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
