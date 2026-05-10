"""
AI 行业竞争格局分析
调用 get_complete_financial_report 获取股票所属行业及财务数据，
交由大模型从行业维度进行竞争格局、周期定位、赛道趋势分析，
返回结构化 JSON 并保存到本地文件。

使用前确保设置环境变量：
    export DEEPSEEK_API_KEY="your_key_here"

用法：
    from llm.stock.industry_analysis import analyze_industry_ai
    result = analyze_industry_ai("300750.SZ")
"""

import json
import os
import re
import sys
from datetime import datetime

_SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _SCRIPTS_DIR)

from stock_info.financial import get_complete_financial_report  # noqa: E402
from llm.model.deepseek import chat                             # noqa: E402

RESULTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "industry_results")

SYSTEM_PROMPT = """你是一位拥有20年经验的A股行业首席分析师，曾主导多份荣获"新财富最佳分析师"的行业深度报告。你对A股各行业的竞争格局、产业链结构、政策周期、技术演进规律有深刻理解。

用户将提供一只A股股票的基本信息（名称、代码、行业）及最近几期财务数据（营收、利润、毛利率、ROE、负债率等）。

你的核心任务：
1. 基于股票所属行业，深度分析当前行业竞争格局与发展阶段；
2. 判断行业所处的产业周期位置（导入期/成长期/成熟期/衰退期），以及当前处于上行/下行/底部/顶部周期；
3. 评估目标公司在行业中的竞争地位（龙头/腰部/尾部）及核心竞争优势/劣势；
4. 挖掘行业未来12个月最重要的催化剂与风险因素；
5. 给出基于行业逻辑的投资评级与可操作建议。

**分析框架要求：**

【行业格局分析】
- 市场集中度（CR3/CR5估算）与竞争烈度
- 行业壁垒类型（技术壁垒/资金壁垒/牌照壁垒/品牌壁垒/规模效应）
- 主要竞争对手列举（A股+海外）及其相对优劣势
- 上下游议价能力分析（供应商集中度 vs 客户集中度）

【产业周期定位】
- 行业所处发展阶段及判断依据
- 当前景气周期位置（基于产能/库存/价格/盈利等先行指标）
- 政策周期：当前政策是顺风（补贴/准入放开）还是逆风（监管收紧/行业整顿）

【公司竞争地位】
- 在行业中的市占率估算及排名
- 核心护城河（技术/品牌/渠道/成本/客户绑定）
- 相较竞争对手的财务质量对比（毛利率/ROE/现金流）
- 公司是否具备"强者恒强"的马太效应特征

【行业催化剂与风险】
- 未来12个月最重要的3个正向催化剂（含时间节点预判）
- 未来12个月最大的3个风险因素（含量化影响估算）

**请只返回如下JSON结构，不要输出任何多余文字：**

{
  "stock_name": "股票名称",
  "ts_code": "股票代码",
  "industry": "所属行业（来自数据，如：电气设备）",
  "industry_track": "细分赛道名称（更精准，如：新能源汽车热管理）",
  "analysis_date": "分析日期 YYYY-MM-DD",

  "industry_overview": {
    "market_size": "行业市场规模估算（如：'2024年全球市场约5000亿元，国内约1200亿元'）",
    "growth_rate": "近3年行业年均增速估算（如：'CAGR约18%'）",
    "development_stage": "导入期|成长期|成熟期|衰退期",
    "stage_rationale": "判断依据（2~3句，引用行业特征数据）",
    "concentration": "市场集中度描述（如：'CR5约45%，分散竞争格局'或'CR3超70%，高度集中'）",
    "competition_intensity": "激烈|较激烈|适中|较弱"
  },

  "cycle_positioning": {
    "current_cycle": "上行周期|景气顶部|下行周期|景气底部|复苏初期",
    "cycle_evidence": [
      "支撑景气判断的具体证据，如：'产品均价2024Q4同比回升12%，库存去化至历史低位'",
      "第二条证据"
    ],
    "policy_stance": "强力支持|温和支持|中性|温和收紧|强力收紧",
    "policy_detail": "当前关键政策描述及其对行业的实质影响",
    "cycle_outlook_6m": "未来6个月景气度方向与幅度预判"
  },

  "competitive_landscape": {
    "barriers": [
      {"type": "技术壁垒|资金壁垒|牌照壁垒|品牌壁垒|规模壁垒|客户壁垒", "strength": "高|中|低", "description": "壁垒具体描述"}
    ],
    "upstream_bargaining": "上游供应商议价能力：强|中|弱，及原因",
    "downstream_bargaining": "下游客户议价能力：强|中|弱，及原因",
    "key_competitors": [
      {
        "name": "竞争对手名称（含股票代码如有）",
        "market_share_pct": 市占率估算（数字，%），
        "strengths": "核心优势",
        "weaknesses": "主要劣势"
      }
    ],
    "substitution_risk": "替代品威胁：高|中|低，及说明"
  },

  "company_position": {
    "market_rank": "行业排名（如：'国内第2、全球第5'）",
    "market_share_pct": 公司市占率估算（数字，%）,
    "competitive_tier": "龙头|准龙头|腰部|尾部",
    "moat_rating": "宽护城河|窄护城河|无护城河",
    "core_advantages": [
      "核心竞争优势描述，须引用财务或业务数据支撑"
    ],
    "core_weaknesses": [
      "主要竞争劣势或风险暴露"
    ],
    "vs_peers_financials": "与行业平均/龙头的财务质量对比（毛利率/ROE/现金流维度）",
    "matthew_effect": true或false,
    "matthew_rationale": "马太效应是否存在及理由"
  },

  "catalysts": [
    {
      "rank": 1,
      "catalyst": "具体催化剂描述，如：'2025H1热管理集成化产品放量，单车价值量从800元提升至1500元'",
      "timeline": "预计时间节点，如：'2025Q2~Q3'",
      "price_impact": "对股价的潜在正向影响估算，如：'+15%~+25%'",
      "probability": "高|中|低",
      "trigger_signal": "可观测的验证信号，如：'看公司Q2订单公告或客户SOP节点'"
    }
  ],

  "risks": [
    {
      "rank": 1,
      "risk": "具体风险描述，如：'碳酸锂价格若再度暴跌至5万元/吨以下，热管理材料成本压力上升，毛利率或承压3~5个百分点'",
      "probability": "高|中|低",
      "impact": "高|中|低",
      "price_impact": "风险实现时对股价的负向影响估算，如：'-20%~-30%'",
      "hedge_signal": "风险预警信号，可提前规避"
    }
  ],

  "industry_investment_thesis": {
    "overall_rating": "强烈推荐|推荐|中性|回避|强烈回避",
    "rating_basis": "基于行业逻辑的1~2句核心评级理由",
    "best_entry_timing": "最佳布局时机描述，如：'景气底部+政策催化落地前1~2个季度'",
    "target_holding_period": "建议持有周期，如：'6~12个月（跨越景气上行周期）'",
    "key_assumption": "核心假设，如：'假设新能源车渗透率2025年达到45%以上'"
  },

  "investment_suggestion": {
    "action": "买入|加仓|持有|观望|减仓|卖出",
    "reason": "2~3句基于行业格局与公司地位的操作建议",
    "entry_price_logic": "介入价格逻辑，如：'当前PE对应行业景气中段估值，具备安全边际'",
    "exit_signal": "止盈/止损信号，如：'行业景气拐头向下（产品价格连续2季度下跌）或估值超过历史90%分位时减仓'"
  }
}"""


def _repair_json(s: str) -> dict | None:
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


def _build_payload(raw: dict, current_price: float | None) -> dict:
    """从完整财务报告中提炼行业分析所需的精简载荷"""
    stock_info = raw.get("stock_info", {})
    fin_stmts  = raw.get("financial_statements", {})
    analysis   = raw.get("analysis", {})

    def _latest_n(records: list, n: int = 4) -> list:
        return sorted(
            [r for r in records if r.get("report_period")],
            key=lambda x: x["report_period"],
            reverse=True,
        )[:n]

    return {
        "stock_info": {
            "ts_code":   stock_info.get("ts_code"),
            "name":      stock_info.get("name"),
            "industry":  stock_info.get("industry"),
            "market":    stock_info.get("market"),
            "list_date": stock_info.get("list_date"),
        },
        "current_price": current_price,
        "income_statements":    _latest_n(fin_stmts.get("income", [])),
        "financial_indicators": _latest_n(fin_stmts.get("indicator", [])),
        "key_metrics": analysis.get("key_metrics", {}),
        "revenue_trend":     analysis.get("financial_trend", {}).get("revenue_trend", []),
        "net_profit_trend":  analysis.get("financial_trend", {}).get("net_profit_trend", []),
    }


def _save(ts_code: str, raw_data: dict, ai_result: dict) -> str:
    os.makedirs(RESULTS_DIR, exist_ok=True)
    code = ts_code.replace(".", "")
    filename = f"{code}_industry_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    path = os.path.join(RESULTS_DIR, filename)
    stock_info = raw_data.get("stock_info", {})
    output = {
        "ts_code":      ts_code,
        "generated_at": datetime.now().isoformat(),
        "stock_name":   stock_info.get("name"),
        "industry":     stock_info.get("industry"),
        "ai_analysis":  ai_result,
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(f"✓ AI行业分析结果已保存: {path}")
    return path


def analyze_industry_ai(ts_code: str, current_price: float | None = None) -> dict:
    """
    AI 行业竞争格局分析入口。

    :param ts_code: 股票代码，如 '300750.SZ'
    :param current_price: 当前股价（可选）
    :return: AI 分析结果 dict（同时写入本地 JSON 文件）
    """
    print(f"\n[AI行业分析] 开始获取 {ts_code} 财务及行业数据...")
    raw = get_complete_financial_report(ts_code, save_to_disk=False)
    if not raw:
        return {"error": f"无法获取 {ts_code} 的财务数据"}

    stock_info = raw.get("stock_info", {})
    name     = stock_info.get("name", ts_code)
    industry = stock_info.get("industry", "未知")
    print(f"[AI行业分析] {name} · {industry}，调用大模型分析...")

    payload = _build_payload(raw, current_price)
    raw_text = chat(
        prompt=(
            f"请对以下股票进行行业竞争格局深度分析：\n\n"
            f"{json.dumps(payload, ensure_ascii=False, indent=2)}"
        ),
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
    code  = _sys.argv[1] if len(_sys.argv) > 1 else "300750.SZ"
    price = float(_sys.argv[2]) if len(_sys.argv) > 2 else None
    result = analyze_industry_ai(code, current_price=price)
    print("\n===== AI 行业分析结果 =====")
    print(json.dumps(result, ensure_ascii=False, indent=2))
