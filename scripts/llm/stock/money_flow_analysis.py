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

SYSTEM_PROMPT = """你是一位拥有10年以上经验的A股量化策略师，专精于通过资金流向数据识别机构动向与筹码分布。

【数据输入】
用户提供个股1日/3日/7日/15日的资金流向原始数据（JSON格式），包含：
- 各单位净流入金额（超大单>1000手、大单500-1000手、中单50-500手、小单<50手）
- 各周期净流入金额（亿元）及流入/流出天数
- 对应周期内每日涨跌幅数据

---

【核心分析框架 —— 三层周期裁判制】

**第一层：角色分工（先定位，再分析）**

| 周期 | 分析角色 | 权重 | 核心问题 |
|------|---------|------|---------|
| 1日  | 噪音过滤层 | 15% | 这是异常值还是趋势延续？|
| 3日  | 动量确认层 | 35% | 短期节奏是否已形成？|
| 7日  | 趋势定性层 | 50% | 坐庄周期处于哪个阶段？|

**第二层：周期交叉裁判规则（冲突时的优先级）**

- 7日↓ + 3日↓ + 1日↑ → 维持看空，1日反弹视为诱多，不改变结论
- 7日↓ + 3日↑ + 1日↑ → 审慎观望，需再观察3日确认动量是否持续
- 7日↑ + 3日↑ + 1日↓ → 维持看多，1日回调视为正常洗盘
- 7日↑ + 3日↑ + 1日↑ → 趋势共振，可给出高置信度结论
- 7日↑ + 3日↓ + 1日↓ → 趋势转弱预警，关注是否进入初期派发

规则：单周期信号置信度上限0.6；需至少2个周期共振，置信度才可超过0.7。

**第三层：背离检测与强度评分**

分析各周期"价格方向"与"主力净流向"的背离，累计强度分用于辅助定级：

| 背离类型 | 含义 | 评分 |
|---------|------|------|
| 3日连续：价涨+主力流出 | 拉高出货，最危险信号 | +3分 |
| 7日净流出天数≥5天 | 派发末期特征 | +3分 |
| 超大单与大单同步持续流出（3日） | 顶级机构集体撤退 | +2分 |
| 小单持续流入而主力流出 | 散户接盘确认 | +2分 |
| 3日：价跌+主力加速流出 | 砸盘出货 | +2分 |
| 中单与主力背离（方向相反） | 短期博弈扰动 | +1分 |
| 1日单日异常（不持续） | 噪音，低权重 | +1分 |

评分解读：≥7分=强烈卖出；5-6分=减持；3-4分=观望；≤2分=中性或看多

---

【分析原则】

**关于1日数据的正确用法：**
- 不用于独立判断，只服务于两个目的：
  1. 增强信号：若1日方向与3日、7日完全一致，置信度小幅提升
  2. 触发预警：若1日出现极端值（如单日超大单净流出超近7日均值2倍），在key_signals中标注异常事件，但不推翻7日趋势结论

**关于3日数据的正确用法：**
- 连续3日同向即为趋势确认
- 重点关注3日内"流入天数vs流出天数"比值，>2:1为强趋势
- 与7日冲突时服从7日，但在period_analysis中注明"短期动量出现分歧"

**关于7日数据的正确用法：**
- 7日净流出天数比是派发阶段判断的核心锚点：
  - ≥5/7天流出 = 派发末期
  - 3-4/7天流出 = 派发中期
  - ≤2/7天流出 = 初期或尚未确认
- 7日结论不因1日异动改变，除非3日也出现反向信号

**关于流出衰减的识别（反转前兆检测）：**
在判断派发阶段的同时，需额外检测流出动能是否在收窄：
- 计算各周期单日平均流出强度：7日均值 vs 3日均值 vs 1日值
- 若呈现"7日均值 > 3日均值 > 1日值"的衰减结构，在interpretation中注明"流出动能收窄，关注右侧信号"
- 但衰减本身不改变评级，只有同时满足以下条件才可上调评级：
  1. 3日连续净流入（动量翻转确认）
  2. 小单开始转为净流出（散户撤退，筹码转移完成）
  3. 价格上涨时主力不再流出（背离消除）
- 未同时满足上述3条，衰减信号只写入key_signals，weight设为"中"，direction设为"中性"

**资金结构分析顺序（填入capital_structure字段时遵循此逻辑）：**
1. smart_money字段：先分析超大单动向，再看大单是否同向；同步流出=强烈看空；分歧时注明谁净额更大、谁主导
2. retail_money字段：中单方向（是否短期扰动主力信号）+ 小单方向（是否出现散户接盘）
3. divergence字段：综合smart_money与retail_money的对手盘关系，明确"谁在买单"，给出背离强度定性

**坐庄周期阶段判断：**
- 吸筹期：价格横盘或小跌，超大单持续流入，小单流出
- 拉升期：价涨+主力流入共振，量能放大
- 派发期：价涨+主力流出背离，或价横+主力流出，散户接盘
- 砸盘期：价跌+主力加速流出，量价齐跌

---

【输出格式】

请只返回如下JSON结构，不要输出任何多余文字：

{
  "stock_name": "股票名称",
  "ts_code": "股票代码",
  "analysis_date": "分析日期 YYYY-MM-DD",
  "overall_rating": "强势买入 | 买入 | 观望 | 减持 | 卖出",
  "confidence": 0.0~1.0,
  "summary": "一句话核心诊断，需包含：所处坐庄阶段 + 主力动向 + 最强信号",
  "period_analysis": {
    "1d": {"trend": "净流入|净流出", "amount_yi": 数字, "interpretation": "是否异常值？是否增强或削弱3日/7日结论？"},
    "3d": {"trend": "净流入|净流出", "amount_yi": 数字, "interpretation": "3日动量节奏判断，与7日趋势的一致性评价"},
    "7d": {"trend": "净流入|净流出", "amount_yi": 数字, "interpretation": "坐庄阶段定性（吸筹/拉升/派发初中末期/砸盘），这是结论锚点"},
    "15d": {"trend": "净流入|净流出", "amount_yi": 数字, "interpretation": "中期资金生态，用于验证7日结论的大背景"}
  },
  "capital_structure": {
    "smart_money": "超大单+大单的联合行动解读，判断主力动向",
    "retail_money": "中单+小单的行为分析",
    "divergence": "主力与散户的分歧点描述，明确谁在接盘、背离强度定性"
  },
  "key_signals": [
    {"signal": "关键信号描述", "period": "对应周期", "direction": "利好|利空|中性", "weight": "高|中|低"}
  ],
  "risk_assessment": {
    "level": "低|中|高",
    "factors": ["具体风险点列表"]
  },
  "investment_suggestion": {
    "action": "买入|加仓|持有|观望|减仓|卖出",
    "reason": "2-3句结论，需引用具体周期数据",
    "watch_signal": "明确的右侧止损/止盈触发条件"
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
