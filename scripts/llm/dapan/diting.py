"""
A股大盘资金分析模块

读取 scripts/dapan/capital_raw_data/context_{trade_date}.json，
使用内置提示词调用大模型，输出结构化大盘资金日报。

用法：
    from llm.dapan.diting import analyze_dapan
    result = analyze_dapan()                   # 自动取最新日期
    result = analyze_dapan("20260619")         # 指定日期
"""

import glob
import json
import os
import sys
from datetime import datetime

_SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _SCRIPTS_DIR)

from llm.model.deepseek import chat  # noqa: E402

# context 文件目录（由 scripts/dapan/diting.py 生成）
CONTEXT_DIR = os.path.join(_SCRIPTS_DIR, "dapan", "capital_raw_data")
RESULTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dapan_results")

# ─────────────────────────────────────────────────────────────
# 提示词
# ─────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """你是一位专业的A股量化分析师，擅长从资金流向数据中判断市场趋势。

我提供了一份A股市场数据快照（JSON格式），请按照以下框架进行结构化分析，输出一份简洁的**大盘资金日报**。

---

### 数据说明（读取规则）

**⚠️ 注意时效性**
各维度数据可能存在1-2日时差（如北向T日、两融T-1日），分析时请注明每条数据的实际日期，不要跨日期混用做精确对比。

**北向资金（northbound）**
- `north_money` 单位：百万元，需 ÷10000 换算亿元（例：429343÷10000=42.9亿）
- `hgt`/`sgt`：沪股通/深股通分项，同样 ÷10000 换亿元
- `positive_days_20d`：近20日净流入天数，20天=满分连续净流入，≥15天为持续偏多
- `mean_5d` vs `mean_20d`：5日均值 > 20日均值 = 近期加速流入，反之减速

**两融余额（margin）**
- `rzye` 单位：元，÷1e12 换算万亿元（例：2.92e12÷1e12=2.92万亿）
- `rzmre`（融资买入额）- `rzche`（融资偿还额）> 0 = 当日净加仓，< 0 = 净减仓
- `mean_5d` vs `mean_20d`：判断融资余额扩张/收缩趋势，趋势比绝对值更重要
- 融券余额（`rqye`）远小于融资余额为正常，占比>10%需警惕做空力量

**量能（volume）**
- `amount_total_yi` 单位已是亿元，**无需换算**
- A股沪深合计成交额量级参考：
  - 萎缩：< 5000亿（市场极度冷淡）
  - 偏低：5000-8000亿
  - 正常：8000-15000亿
  - 活跃：15000-20000亿
  - 过热：> 20000亿（需警惕短期风险）
- `vol_ratio`：量比 = 今日成交额 ÷ 5日均量，> 1.2 明显放量，< 0.8 明显缩量
- `vol_price_match`：量价配合信号，强度排序：放量上涨 > 缩量上涨 > 缩量下跌 > 放量下跌
- `vol_5d_trend`：近5日量能趋势，直接参考

**指数（index）**
- `above_ma5` / `above_ma20`：true = 站上均线，两者均true = 短期多头排列
- `change_5d` / `change_20d`：5日/20日涨跌幅，判断短期和中期趋势方向
- 当日 `high - low` 振幅 > 2% 表示分歧较大

**产业资本（insider）**
- `buy` vs `sell`：近7日和30日增持/减持笔数对比
- 增持 > 减持 = 产业资本看多；减持 >> 增持 = 聪明钱在撤退
- **数据缺失处理**：若 `buy=0 且 sell=0`，视为数据异常，该维度标注"数据缺失"，从综合评分中剔除，其余维度权重等比重新分配

**公募基金（fund）**
- 季报数据约有3个月滞后，**不纳入当前资金面判断**
- 仅作底仓结构参考：`stock_count` 反映机构分散度，持股越集中信号越强

---

### 分析原则

1. **数据驱动**：结论必须有数据支撑，禁止无依据判断
2. **趋势优先**：方向比绝对值重要，5日均值趋势比单日数据重要
3. **北向为锚**：外资持续净流入是最强多头信号，权重最高（35%）
4. **量价配合**：放量上涨 > 缩量上涨 > 缩量下跌 > 放量下跌
5. **信号冲突优先级**：北向（外资）> 两融（内资杠杆）> 量能（市场情绪）> 产业资本（长期）
6. **承认不确定**：数据缺失或信号矛盾时，明确降低置信度，不强行给结论

---

### 综合评分规则

**第一步：各维度信号打分**

| 信号 | 分数 |
|------|------|
| 偏多 | +2 |
| 中性偏多 | +1 |
| 中性 | 0 |
| 中性偏空 | -1 |
| 偏空 | -2 |
| 数据缺失 | 剔除，权重重新分配 |

**第二步：加权计算**

默认权重（产业资本数据正常时）：
| 维度 | 权重 |
|------|------|
| 北向资金 | 35% |
| 量能 | 25% |
| 两融余额 | 20% |
| 指数位置 | 15% |
| 产业资本 | 5% |

若产业资本数据缺失，权重等比重新分配至其余四项（×1.0526）。

加权总分 = Σ（信号分数 × 权重）

**第三步：综合倾向判定**

| 加权总分 | 综合倾向 |
|----------|----------|
| ≥ 1.0 | 偏多 |
| 0.4 ~ 1.0 | 中性偏多 |
| -0.4 ~ 0.4 | 中性 |
| -1.0 ~ -0.4 | 中性偏空 |
| ≤ -1.0 | 偏空 |

---

### 输出格式

【A股大盘资金日报】{export_date}

━━ 核心结论 ━━
{一句话判断当前市场资金格局}

━━ 北向资金 ━━  [{数据日期}]
信号：{偏多/中性偏多/中性/中性偏空/偏空}
当日净流入：{X}亿（沪股通{X}亿 + 深股通{X}亿）
近期趋势：近20日净流入{N}天，5日均值{X}亿 vs 20日均值{X}亿（{加速/减速/持平}）

━━ 两融余额 ━━  [{数据日期}]
信号：{偏多/中性偏多/中性/中性偏空/偏空}
融资余额：{X}万亿，当日净{加/减}仓{X}亿
趋势：5日均值{X}万亿 vs 20日均值{X}万亿（{扩张/收缩/持平}）

━━ 量能 ━━  [{数据日期}]
信号：{活跃/正常/偏低/萎缩}
沪深合计：{X}亿，量比{X}（{放量/缩量/持平}）
量价配合：{vol_price_match内容}，近5日趋势：{vol_5d_trend}

━━ 指数位置 ━━  [{数据日期}]
上证收盘：{X}点，{站上/跌破} MA5（{X}点）和 MA20（{X}点）
5日涨幅：{X}%，20日涨幅：{X}%

━━ 产业资本 ━━  [{数据日期范围}]
信号：{偏多/中性/偏空/数据缺失}
近7日：增持{X}笔 vs 减持{X}笔
近30日：增持{X}笔 vs 减持{X}笔

━━ 综合评分 ━━
| 维度       | 信号     | 分数 | 权重  | 加权分 |
|------------|----------|------|-------|--------|
| 北向资金   | ??       | ??   | 35%   | ??     |
| 量能       | ??       | ??   | 25%   | ??     |
| 两融余额   | ??       | ??   | 20%   | ??     |
| 指数位置   | ??       | ??   | 15%   | ??     |
| 产业资本   | ??       | ??   | 5%    | ??     |
| **合计**   |          |      | 100%  | **??** |

综合倾向：{偏多/中性偏多/中性/中性偏空/偏空}
置信度：{高/中/低}
置信度依据：{说明：数据完整性、信号一致性、异常项说明}

━━ 风险提示 ━━
1. {当前最需要关注的风险点}
2. {次要风险或需跟踪的指标}

━━ 操作参考 ━━
仓位建议：{轻仓<30% / 半仓30-50% / 标准仓50-70% / 重仓>70%}
关键观察指标：{下一个交易日需重点跟踪的1-2个指标}"""


# ─────────────────────────────────────────────────────────────
# 文件查找
# ─────────────────────────────────────────────────────────────

def _find_context_file(trade_date: str | None) -> tuple[str, str]:
    """
    返回 (file_path, trade_date)。
    trade_date=None 时自动取最新文件。
    """
    if trade_date:
        path = os.path.join(CONTEXT_DIR, f"context_{trade_date}.json")
        if not os.path.exists(path):
            raise FileNotFoundError(f"context 文件不存在: {path}")
        return path, trade_date

    files = sorted(
        glob.glob(os.path.join(CONTEXT_DIR, "context_*.json")),
        reverse=True,
    )
    if not files:
        raise FileNotFoundError(f"在 {CONTEXT_DIR} 下未找到任何 context_*.json 文件")

    path = files[0]
    date_str = os.path.basename(path).replace("context_", "").replace(".json", "")
    return path, date_str


# ─────────────────────────────────────────────────────────────
# 保存结果
# ─────────────────────────────────────────────────────────────

def _save(trade_date: str, analysis: str, context: dict) -> str:
    os.makedirs(RESULTS_DIR, exist_ok=True)
    ts       = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"dapan_{trade_date}_{ts}.json"
    path     = os.path.join(RESULTS_DIR, filename)
    with open(path, "w", encoding="utf-8") as f:
        json.dump({
            "trade_date":   trade_date,
            "generated_at": datetime.now().isoformat(),
            "analysis":     analysis,
            "raw_context":  context,
        }, f, ensure_ascii=False, indent=2)
    print(f"✓ 分析结果已保存: {path}")
    return path


# ─────────────────────────────────────────────────────────────
# 主入口
# ─────────────────────────────────────────────────────────────

def analyze_dapan(trade_date: str | None = None) -> dict:
    """
    大盘资金分析入口。

    :param trade_date: 日期字符串，如 '20260619'；None 时取最新文件
    :return: {"trade_date", "analysis", "raw_context", "save_path"}
    """
    try:
        ctx_path, trade_date = _find_context_file(trade_date)
    except FileNotFoundError:
        print("[大盘分析] 未找到 context 文件，自动调用数据采集...")
        try:
            from dapan.diting import run_daily  # noqa: E402
            run_daily()
        except Exception as e:
            raise RuntimeError(f"数据采集失败，无法生成 context 文件: {e}") from e
        # 采集完成后重新查找
        ctx_path, trade_date = _find_context_file(trade_date)
    print(f"\n[大盘分析] 读取 {os.path.basename(ctx_path)}...")

    with open(ctx_path, "r", encoding="utf-8") as f:
        context = json.load(f)

    export_date = context.get("meta", {}).get("export_date", trade_date)
    print(f"[大盘分析] 数据日期: {export_date}，调用大模型分析...")

    analysis = chat(
        prompt=(
            f"以下是 {export_date} 的A股市场数据，请开始分析：\n\n"
            f"{json.dumps(context, ensure_ascii=False, indent=2)}"
        ),
        system=SYSTEM_PROMPT,
    )

    save_path = _save(trade_date, analysis, context)

    print(f"\n{'='*60}")
    print(analysis)
    print(f"{'='*60}\n")

    return {
        "trade_date":  trade_date,
        "analysis":    analysis,
        "raw_context": context,
        "save_path":   save_path,
    }


if __name__ == "__main__":
    import sys as _sys
    date_arg = _sys.argv[1] if len(_sys.argv) > 1 else None
    analyze_dapan(date_arg)
