"""
美股跟踪分析
基于A股股票的美股映射关系，获取对标美股近3天走势，
结合A股基本面数据，分析美股走势对A股的影响传导，
返回结构化 JSON 并保存到本地文件。

使用前确保设置环境变量：
    export DEEPSEEK_API_KEY="your_key_here"

用法：
    from llm.stock.us_tracker import analyze_us_mapping_ai
    result = analyze_us_mapping_ai("300750.SZ")
"""

import json
import os
import re
import sys
from datetime import datetime, timedelta

_SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _SCRIPTS_DIR)

from stock_info.financial import get_complete_financial_report  # noqa: E402
from llm.model.deepseek import chat                             # noqa: E402

RESULTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "us_tracker_results")

SYSTEM_PROMPT = """你是一位拥有15年经验的跨境投资策略分析师，专注于A股与美股之间的产业链传导逻辑。

用户将提供一只A股股票的基本信息（名称、代码、行业）及最近几期财务数据。
**美股映射标的由你自行根据该A股所属细分行业独立识别和选择，不依赖用户输入，不得使用与行业无关的热门股凑数。**

你的核心任务：
1. **首先严格锁定该A股的细分行业**，自主在美股中寻找同一细分行业或产业链直接上下游的标的；
2. 对你选定的每只美股，分析其近3天走势对该A股的可能影响方向和传导路径；
3. 综合判断当前美股情绪对该A股的影响程度（强/中/弱）及方向（正向/负向/中性）；
4. 评估该A股自身基本面对冲美股波动的能力（即独立行情潜力）；
5. 给出基于美股联动逻辑的操作建议。

---

## 【第一步：行业定位与映射标的筛选（最关键）】

在开始分析前，必须先完成以下行业定位流程：

**Step 1 - 识别A股细分赛道**
将该A股归类到以下细分层级（举例）：
- 农业 → 种业/养殖/农化/农机/农业科技/粮食贸易
- 半导体 → 设计/制造/封测/设备/材料
- 新能源车 → 整车/电池/电机/热管理/充电桩
- 消费 → 餐饮/零售/品牌服装/食品饮料
- 医药 → CXO/创新药/仿制药/医疗器械/医美

**Step 2 - 在美股中寻找强相关标的（按优先级排序）**

优先级1（直接映射，映射强度8-10分）：
- 同细分行业的美股龙头（如：大北农→美股农业巨头ADM/BG/MOS/CF）
- 直接客户或供应商关系
- 同类产品的竞争对手

优先级2（间接映射，映射强度4-7分）：
- 产业链上下游（如：种业→农化→粮食贸易链条）
- 大宗商品价格敏感标的（如：养殖→豆粕→CBOT大豆期货相关股）
- 技术授权方/专利持有方

优先级3（情绪映射，映射强度1-3分，仅在找不到前两类时使用）：
- 行业ETF走势（如：MOO农业ETF、XBI生物科技ETF）
- 宏观情绪传导（汇率/利率敏感型）

**Step 3 - 强制排除规则（违反则输出invalid_mapping警告）**
以下情况禁止列为映射标的：
- 与该A股无直接行业关联的科技龙头（如：农业股不得映射至英伟达、特斯拉）
- 仅因"同为A股热门赛道"而关联的标的
- 映射理由为"市场情绪整体传导"而非行业逻辑的标的

如果在美股中确实找不到强相关标的，应在 `mapping_gap` 字段中说明原因，并给出最接近的替代参考指标（如期货价格、行业ETF）。

---

## 【分析框架】

【映射关系识别】
- 列出所有美股映射标的及对应关系类型（核心客户/重要供应商/行业龙头/技术对标/情绪映射）
- 映射强度评分（1-10分，10分表示最直接、影响最大）
- 若映射标的为行业ETF或期货相关标的，需特别注明

【美股走势影响分析】（每只你自主选定的美股单独分析，走势数据由你根据已有知识或截止分析日期的最新信息判断）
- 近3天累计涨跌幅及波动特征
- 美股走势背后的驱动力（业绩/行业/宏观/事件）
- 对该A股的传导路径（商业逻辑/供应链/估值/情绪）
- 影响方向（正向/负向/中性）及影响幅度估算

【综合传导评估】
- 多只美股影响的汇总方向（净影响为正/负/中性）
- A股自身逻辑强度（强：独立行情/中：部分跟随/弱：完全跟风）
- 当前最适合的操作基调（进攻/防守/观望）

【操作建议】
- 基于美股联动的买卖时机判断
- 止损/止盈参考信号（美股关键价位或事件）

---

**请只返回如下JSON结构，不要输出任何多余文字：**

{
  "stock_code": "A股代码",
  "stock_name": "股票名称",
  "industry": "所属行业",
  "sub_sector": "细分赛道，如：饲料原料/种业/农化",
  "analysis_date": "分析日期 YYYY-MM-DD",
  "data_date": "美股数据截止日期 YYYY-MM-DD",

  "industry_alignment": {
    "a_share_sub_sector": "该A股细分赛道",
    "us_search_scope": "在美股中搜索的行业范围说明",
    "mapping_gap": "若无强相关美股标的，说明原因及替代参考指标（无则填null）",
    "excluded_stocks": ["被排除的不相关热门股列表，如：TSLA、NVDA"]
  },

  "us_mapping_summary": [
    {
      "us_code": "美股代码",
      "us_name": "公司名称",
      "mapping_type": "核心客户|供应商|行业龙头|技术对标|情绪映射|行业ETF",
      "mapping_strength": 8,
      "relationship_detail": "具体关系说明，必须包含行业逻辑，如：'ADM是全球农业大宗商品龙头，与大北农同处粮食/饲料产业链，其大豆压榨业务利润率传导至国内豆粕价格，进而影响大北农饲料原料成本'",
      "invalid_mapping": false
    }
  ],

  "us_performance_analysis": [
    {
      "us_code": "美股代码",
      "us_name": "公司名称",
      "recent_3d_change_pct": -2.15,
      "recent_3d_volatility": "波动特征描述，如：'先涨后跌，振幅较大'",
      "underlying_driver": "走势背后的驱动力分析",
      "transmission_path": "传导路径说明，必须是行业链条逻辑，不可为泛市场情绪",
      "impact_direction": "positive|negative|neutral",
      "impact_magnitude": "高|中|低",
      "impact_reasoning": "影响逻辑简述"
    }
  ],

  "aggregate_impact": {
    "net_direction": "positive|negative|neutral",
    "net_direction_score": 0,
    "confidence": "高|中|低",
    "key_driver_us": "最影响该A股的核心美股标的是什么",
    "a_share_own_strength": "strong|medium|weak",
    "a_share_own_strength_reason": "自身基本面支撑强度说明",
    "offsetting_factor": "是否有对冲因素（如：内资主导/政策独立/业绩独立）"
  },

  "catalyst_alerts": [
    {
      "us_code": "美股代码",
      "event": "即将发生的催化事件",
      "expected_date": "YYYY-MM-DD",
      "potential_impact": "对A股的可能影响方向与幅度",
      "action_signal": "应关注的操作信号"
    }
  ],

  "risk_alerts": [
    {
      "risk_type": "美股回调风险|供应链脱钩|竞争加剧|政策风险|大宗商品价格风险",
      "description": "具体风险描述",
      "trigger_level": "触发阈值",
      "suggested_action": "跌破触发阈值后的建议操作"
    }
  ],

  "investment_conclusion": {
    "us_sentiment": "偏多|偏空|中性",
    "a_share_independence": "强独立|中跟随|弱跟风",
    "overall_rating": "进攻|防守|观望",
    "rating_basis": "核心判断理由（2~3句）",
    "entry_signal": "介入信号描述",
    "exit_signal": "退出信号描述",
    "key_watch_level": "关键观察价位/事件"
  },

  "trading_suggestion": {
    "action": "加仓|持有|减仓|清仓|观望",
    "reason": "操作理由简述",
    "position_advice": "仓位建议",
    "stop_loss_signal": "止损触发信号",
    "take_profit_signal": "止盈触发信号"
  }
}"""


def _repair_json(s: str) -> dict | None:
    for i in range(len(s), 0, -1):
        fragment = s[:i].rstrip().rstrip(',')
        opens_brace = fragment.count('{') - fragment.count('}')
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


def _get_us_performance(us_codes: list) -> dict:
    """
    获取美股近3天走势数据
    实际使用时建议替换为真实API调用（如 yfinance）
    """
    # 模拟数据 - 实际使用时请替换为真实数据源
    mock_data = {
        "TSLA": {
            "data": [
                {"date": "2026-05-08", "close": 398.75, "change_pct": -1.50, "volume": 87000000},
                {"date": "2026-05-09", "close": 410.83, "change_pct": 3.03, "volume": 98000000},
                {"date": "2026-05-10", "close": 402.15, "change_pct": -2.11, "volume": 102000000}
            ],
            "cumulative_change": -0.65
        },
        "NVDA": {
            "data": [
                {"date": "2026-05-08", "close": 382.70, "change_pct": -0.90, "volume": 58000000},
                {"date": "2026-05-09", "close": 392.30, "change_pct": 2.50, "volume": 72000000},
                {"date": "2026-05-10", "close": 385.20, "change_pct": -1.80, "volume": 65000000}
            ],
            "cumulative_change": -0.23
        },
        "VRT": {
            "data": [
                {"date": "2026-05-08", "close": 125.30, "change_pct": 0.50, "volume": 3500000},
                {"date": "2026-05-09", "close": 128.45, "change_pct": 2.51, "volume": 4200000},
                {"date": "2026-05-10", "close": 126.80, "change_pct": -1.28, "volume": 3800000}
            ],
            "cumulative_change": 1.72
        }
    }

    result = {}
    for code in us_codes:
        if code in mock_data:
            result[code] = mock_data[code]
    return result


def _build_payload(raw: dict, us_performance: dict, current_price: float | None = None) -> dict:
    """构建发送给大模型的载荷"""
    stock_info = raw.get("stock_info", {})
    fin_stmts = raw.get("financial_statements", {})
    analysis = raw.get("analysis", {})

    def _latest_n(records: list, n: int = 4) -> list:
        return sorted(
            [r for r in records if r.get("report_period")],
            key=lambda x: x["report_period"],
            reverse=True,
        )[:n]

    return {
        "stock_info": {
            "ts_code": stock_info.get("ts_code"),
            "name": stock_info.get("name"),
            "industry": stock_info.get("industry"),
            "market": stock_info.get("market"),
        },
        "current_price": current_price,
        "financial_summary": {
            "revenue_trend": analysis.get("financial_trend", {}).get("revenue_trend", [])[:4],
            "net_profit_trend": analysis.get("financial_trend", {}).get("net_profit_trend", [])[:4],
            "latest_roe": _latest_n(fin_stmts.get("indicator", []), 1)[0].get("roe") if _latest_n(fin_stmts.get("indicator", []), 1) else None,
        },
        "us_mapping_performance": us_performance
    }


def _save(ts_code: str, raw_data: dict, ai_result: dict) -> str:
    os.makedirs(RESULTS_DIR, exist_ok=True)
    code = ts_code.replace(".", "")
    filename = f"{code}_us_tracker_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    path = os.path.join(RESULTS_DIR, filename)
    stock_info = raw_data.get("stock_info", {})
    output = {
        "ts_code": ts_code,
        "generated_at": datetime.now().isoformat(),
        "stock_name": stock_info.get("name"),
        "industry": stock_info.get("industry"),
        "ai_analysis": ai_result,
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(f"✓ 美股跟踪分析结果已保存: {path}")
    return path


def analyze_us_mapping_ai(ts_code: str, current_price: float | None = None) -> dict:
    """
    美股跟踪分析入口（基于A股的美股映射）

    :param ts_code: A股股票代码，如 '300750.SZ'
    :param current_price: A股当前股价（可选）
    :return: AI分析结果 dict（同时写入本地JSON文件）
    """
    print(f"\n[美股跟踪分析] 开始获取 {ts_code} 财务数据...")
    raw = get_complete_financial_report(ts_code, save_to_disk=False)
    if not raw:
        return {"error": f"无法获取 {ts_code} 的财务数据"}

    stock_info = raw.get("stock_info", {})
    name = stock_info.get("name", ts_code)
    industry = stock_info.get("industry", "未知")
    print(f"[美股跟踪分析] {name} · {industry}")

    # TODO: 这里应该根据行业/公司动态识别美股映射标的
    # 目前使用预设映射，实际使用时可调用独立的 mapping 模块
    us_codes = ["TSLA", "NVDA", "VRT"]  # 示例

    print(f"[美股跟踪分析] 获取美股映射数据: {', '.join(us_codes)}...")
    us_performance = _get_us_performance(us_codes)

    print(f"[美股跟踪分析] 调用大模型进行传导分析...")
    payload = _build_payload(raw, us_performance, current_price)

    raw_text = chat(
        prompt=(
            f"请对以下A股进行美股映射传导分析：\n\n"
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
    code = _sys.argv[1] if len(_sys.argv) > 1 else "300750.SZ"
    price = float(_sys.argv[2]) if len(_sys.argv) > 2 else None
    result = analyze_us_mapping_ai(code, current_price=price)
    print("\n===== 美股跟踪分析结果 =====")
    print(json.dumps(result, ensure_ascii=False, indent=2))
