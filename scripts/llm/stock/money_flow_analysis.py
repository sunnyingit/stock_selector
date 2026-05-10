"""
AI 资金流向分析
调用 get_stock_moneyflow_analysis 获取原始数据，交由 DeepSeek 大模型解读，
返回结构化 JSON 并保存到本地文件。

使用前确保设置环境变量：
    export DEEPSEEK_API_KEY="your_key_here"

用法：
    from llm.stock.money_flow_analysis import analyze_moneyflow_ai
    result = analyze_moneyflow_ai("600519.SH")
"""

import json
import os
import re
import sys
from datetime import datetime

# 路径：scripts/llm/stock/ → scripts/
_SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _SCRIPTS_DIR)

from stock_info.money_flow import get_stock_moneyflow_analysis  # noqa: E402
from llm.model.deepseek import chat                             # noqa: E402

RESULTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results")

SYSTEM_PROMPT = """你是一位拥有10年以上经验的A股量化策略师，专精于通过资金流向数据识别机构动向与筹码分布。你的核心任务是穿透数据，诊断个股是否正在被主力抛售，并评估抛压的持续性。

用户会提供一只股票最近1/3/7/15日的资金流向原始数据（JSON格式），包括：
- 主力净流入金额（超大单、大单、中单、小单）
- 净流入金额（亿元）
- 每日涨跌幅
- 各周期的净流入/流出天数

请运用"吸筹-拉升-派发-砸盘"的坐庄周期理论，结合"价格与资金流向的背离/共振"关系，进行批判性分析。**分析时，务必遵循以下逻辑链条：**
1.  **识别阶段**：根据多周期资金交叉，判断个股处于派发（抛售）初期、中期还是末期。
2.  **验证背离**：重点检查股价上涨时，主力资金是否在流出（拉高出货）；或股价下跌时，主力流出是否加速（砸盘出货）。
3.  **分析结构**：剖析超大单与大单（聪明钱）的合力或分化，以及它们与中小单（散户）的对手盘关系。

**请只返回如下JSON结构，不要输出任何多余文字：**

{
  "stock_name": "股票名称",
  "ts_code": "股票代码",
  "analysis_date": "分析日期 YYYY-MM-DD",
  "overall_rating": "强势买入 | 买入 | 观望 | 减持 | 卖出",
  "confidence": 0.0~1.0,
  "summary": "一句话给出核心诊断结论，例如：'主力正利用横盘震荡大规模派发，筹码集中度快速下降，抛压初现。'",
  "period_analysis": {
    "1d":  {"trend": "净流入|净流出", "amount_yi": 数字, "interpretation": "结合当日涨跌，说明是主动攻击、对倒拉抬还是拉高出货。"},
    "3d":  {"trend": "净流入|净流出", "amount_yi": 数字, "interpretation": "研判短期抛售节奏。"},
    "7d":  {"trend": "净流入|净流出", "amount_yi": 数字, "interpretation": "判断周线级别的趋势，是洗盘还是出货。"},
    "15d": {"trend": "净流入|净流出", "amount_yi": 数字, "interpretation": "定性中期资金趋势，判断是建仓期结束的回落，还是已完成主升浪的全面出货。"}
  },
  "capital_structure": {
    "smart_money": "深度解读超大单+大单的联合行动。分析它们是共识性出逃，还是大单在承接超大单的抛压（机构间换手）。结论必须指向'主力动向'。",
    "retail_money": "分析中单+小单的行为，是恐慌性跟随抛售，还是在逆势接盘。",
    "divergence": "精确描述主力与散户的分歧点。"
  },
  "key_signals": [
    {"signal": "清晰地列出1-3个最关键的抛售或异常信号。", "period": "对应周期", "direction": "利好|利空|中性", "weight": "高|中|低"}
  ],
  "risk_assessment": {
    "level": "低|中|高",
    "factors": ["基于抛售逻辑的具体风险点"]
  },
  "investment_suggestion": {
    "action": "买入|加仓|持有|观望|减仓|卖出",
    "reason": "给出2-3句结论性建议，直接关联抛售行为。",
    "watch_signal": "明确的右侧纠错或止盈/止损信号。"
  }
}"""


def _repair_json(s: str) -> dict | None:
    """尝试修复被截断的 JSON：从末尾向前找最近的合法截断点并补齐括号"""
    for i in range(len(s), 0, -1):
        fragment = s[:i].rstrip().rstrip(',')
        opens_brace   = fragment.count('{') - fragment.count('}')
        opens_bracket = fragment.count('[') - fragment.count(']')
        if opens_brace < 0 or opens_bracket < 0:
            continue
        try:
            return json.loads(fragment + ']' * opens_bracket + '}' * opens_brace)
        except json.JSONDecodeError:
            continue
    return None


def _extract_json(text: str) -> dict:
    """从 LLM 返回文本中提取 JSON，兼容 markdown 代码块包裹和截断响应"""
    m = re.search(r"```(?:json)?\s*([\s\S]+?)(?:\s*```|$)", text)
    candidate = m.group(1).strip() if m else text.strip()

    try:
        return json.loads(candidate)
    except json.JSONDecodeError:
        pass

    repaired = _repair_json(candidate)
    if repaired is not None:
        print("⚠️  JSON 截断，已自动修复")
        return repaired

    raise json.JSONDecodeError("无法解析或修复 JSON", candidate, 0)


def _save(ts_code: str, raw_data: dict, ai_result: dict) -> str:
    os.makedirs(RESULTS_DIR, exist_ok=True)
    code = ts_code.replace(".", "")
    filename = f"{code}_ai_moneyflow_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    path = os.path.join(RESULTS_DIR, filename)
    output = {
        "ts_code": ts_code,
        "generated_at": datetime.now().isoformat(),
        "stock_name": raw_data.get("stock_info", {}).get("name"),
        "industry": raw_data.get("stock_info", {}).get("industry"),
        "raw_analysis_time": raw_data.get("analysis_time"),
        "ai_analysis": ai_result,
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(f"✓ AI分析结果已保存: {path}")
    return path


def analyze_moneyflow_ai(ts_code: str) -> dict:
    """
    AI 资金流向分析入口。

    :param ts_code: 股票代码，如 '600519.SH'
    :return: AI 分析结果 dict（同时写入本地 JSON 文件）
    """
    print(f"\n[AI资金分析] 开始获取 {ts_code} 资金流向数据...")
    raw = get_stock_moneyflow_analysis(ts_code, save_json=False, print_report=False)
    if not raw:
        return {"error": f"无法获取 {ts_code} 的资金流向数据"}

    print("[AI资金分析] 数据获取完成，调用大模型分析...")
    raw_text = chat(
        prompt=f"请分析以下股票的资金流向数据：\n\n{json.dumps(raw, ensure_ascii=False, indent=2)}",
        system=SYSTEM_PROMPT,
    )

    try:
        result = _extract_json(raw_text)
    except json.JSONDecodeError:
        print("⚠️  JSON 解析失败，返回原始文本")
        result = {"raw_response": raw_text}

    _save(ts_code, raw, result)
    return result


if __name__ == "__main__":
    import sys as _sys
    code = _sys.argv[1] if len(_sys.argv) > 1 else "600519.SH"
    result = analyze_moneyflow_ai(code)
    print("\n===== AI 分析结果 =====")
    print(json.dumps(result, ensure_ascii=False, indent=2))
