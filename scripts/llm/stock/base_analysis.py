"""
公司基本面分析（非财务维度）
调用 get_stock_comprehensive_data 获取公司全面数据（业务、技术、订单、治理等），
交由大模型从非财务角度进行公司核心业务、技术、订单、政策、供应链、竞争、治理等分析，
返回结构化 JSON 并保存到本地文件。

使用前确保设置环境变量：
    export DEEPSEEK_API_KEY="your_key_here"

用法：
    from llm.stock.company_analysis import analyze_company_fundamental
    result = analyze_company_fundamental("300750.SZ")
"""

import json
import os
import re
import sys
from datetime import datetime

_SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _SCRIPTS_DIR)

from stock_info.comprehensive import get_stock_comprehensive_data  # noqa: E402
from stock_info.market import get_stock_valuation_metrics          # noqa: E402
from llm.model.deepseek import chat                                 # noqa: E402

RESULTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "company_results")

SYSTEM_PROMPT = """你是一位拥有20年经验的A股基本面分析师，专注于公司非财务维度的深度研究。你对上市公司的业务模式、技术壁垒、订单结构、政策敏感度、供应链依赖、治理风险，以及量价行为与内部人交易信号等有深刻洞察。

用户将提供一只A股股票的基本面综合数据，包含：公司简介、主营业务构成、核心技术或专利、客户与订单信息、供应链情况、股权结构、公司治理、政策关联度、ESG信息，以及近期价格走势、量比、7周均线、股东增减持记录等市场行为数据。

【重要约束】本次分析不涉及营收、利润、毛利率、负债率、ROE、现金流等财务报表指标，仅从非财务角度（含市场行为）进行评估。

**分析框架：**

【核心业务分析】
- 公司最主要的业务线及收入贡献结构（按产品/服务类型）
- 商业模式类型（B2B/B2C/B2G、平台型/产品型/解决方案型）
- 市场地位（市占率估算、品牌影响力、区域覆盖度）

【核心技术分析】
- 关键技术与专利布局（发明专利数量、核心工艺）
- 技术自主可控程度（是否依赖进口、是否存在卡脖子风险）
- 技术领先性判断（领先/持平/落后，与行业主流对比）

【订单与客户分析】请按以下维度对目标公司进行深度分析：
## 1. 客户结构全景,这个是必须的，包括国外的，一定要给出客户近期的*股价*变化
- 客户类型分布（政府/国企/外资/大型民企/中小企业，各占比）
- 前五大客户名称、代码、给我查下一下近期客户的股价
- 国内/海外客户收入拆分及趋势，特别给我查下国外客户的股价
- 客户集中度风险评估（CR1/CR5）

## 2. 下游采购商全景（按业务板块展开）
对每个主要业务板块，分别列出：
- 直接采购商（Tier1客户）及其终端应用场景
- 代表性客户的上市信息（交易所/代码）
- 代表性客户的近期股价走势与经营状况
- 该板块对公司收入的贡献及增速
- 采购商景气度对公司订单的传导逻辑

## 3. 订单稳定性分析
- 长期协议占比及主要条款特征（定价机制/最低采购量）
- 客户黏性来源（技术壁垒/认证壁垒/定制化程度）
- 订单可见度（在手订单/已签协议覆盖周期）
- 历史客户流失率及原因

## 4. 订单获取方式
- 主要获取路径（招投标/战略合作/渠道分销/直销）
- 新客户开发周期与认证门槛
- 定价模式（固定价/随行就市/成本联动）

## 5. 核心风险与催化剂
- 客户侧风险（价格战/自供替代/集中度过高）
- 新兴需求催化（列举具体下游新场景及量化预期）
- 采购商股价与公司订单的相关性判断

## 输出要求
- 国内上市客户注明A股代码及最新股价表现
- 海外上市客户注明交易所及股价趋势
- 每个板块末尾给出"逻辑链总结"：采购商景气→订单量→公司营收影响的传导路径
- 语言简洁，数据优先，结论明确

【供应链与关键资源依赖】
- 上游关键原材料/设备/IP的供应商依赖度
- 生产交付瓶颈（产能限制、外包比例、交付周期）
- 关键人才与生态依赖

【国家政策引导地位】
- 是否属于政策鼓励方向（新质生产力、国产替代、数字经济、双碳、专精特新等）
- 政策支持信号（政府补贴、税收优惠、国家项目承担、小巨人/单项冠军入选）
- 潜在政策监管风险

【治理与管理稳定性】
- 股权结构稳定性（实控人、质押、增减持）
- 公司治理历史（违规记录、诉讼、处罚）
- 战略定力（跨界并购、主业变更频率）

【市场行为分析】（基于量价与内部人交易数据）
- 近期价格趋势：结合日线数据判断短期趋势方向（上涨/震荡/下跌）及强度
- 量比信号：当前量比水平对成交活跃度及市场关注度的含义
- 7周均线位置：当前价格与7周均线的相对位置（上方/下方/交叉），判断中期趋势
- 股东增减持信号：近期股东增持/减持的规模、频率及对应含义（看好/看空/套现）
- 综合量价筹码评估：整体市场行为偏多、偏空还是中性

【风险矩阵（非财务类）】
列出技术路线风险、供应链风险、订单集中度风险、政策风险、核心人才流失风险，每个标注高/中/低

【综合评价】
- 整体健康度（高/中/低风险趋势）
- 1-2个最关键优势
- 1-2个最值得关注的风险

**请只返回如下JSON结构，不要输出任何多余文字：**

{
  "stock_name": "股票名称",
  "ts_code": "股票代码",
  "industry": "所属行业",
  "analysis_date": "YYYY-MM-DD",

  "business_overview": {
    "main_businesses": [
      {"name": "业务名称", "revenue_contribution": "占主营收入比例估算", "characteristics": "业务特点描述"}
    ],
    "business_model": "商业模式描述,如:B2B工业品供应商",
    "market_rank": "市场地位(如:国内前三)",
    "market_share_estimate": "市占率估算,如:~15%",
    "brand_strength": "强|中|弱|新兴",
    "regional_coverage": "区域覆盖情况"
  },

  "technology_analysis": {
    "key_technologies": [
      {"name": "技术名称", "description": "技术描述", "patent_count": 0}
    ],
    "tech_independence": "自主可控描述,如:全部自研/部分依赖进口/严重依赖外部",
    "import_risk": "高|中|低",
    "tech_leadership": "领先|持平|落后",
    "tech_leadership_rationale": "判断依据",
    "rnd_personnel_ratio": "研发人员占比(如:~30%)",
    "rnd_positioning": "与同行研发强度对比描述"
  },

  "customer_order_analysis": {
    "customer_types": [
      {"type": "政府/G端|国企/央企|大型民企|中小企|个人|海外", "proportion_estimate": "占比估算"}
    ],
    "customer_concentration": "高度集中|相对集中|分散",
    "top_customer_risk": "高|中|低",
    "order_stability": "高|中|低",
    "order_visibility": "订单可见度描述,如:在手订单可覆盖未来6个月生产",
    "order_acquisition_mode": "招投标|战略合作|框架协议|渠道分销|直销",
    "repeat_purchase_rate": "复购率描述(如适用)",
    "key_customers": ["重要客户举例"]
  },

  "supply_chain_analysis": {
    "upstream_dependence": "上游描述",
    "supplier_concentration": "供应商集中度高|中|低",
    "single_supplier_risk": "高|中|低",
    "bottleneck_risk": "产能瓶颈描述,或'无明显瓶颈'",
    "outsourcing_ratio": "外包比例估算",
    "key_talent_dependence": "关键人才依赖程度及风险评估",
    "ecosystem_dependence": "对外部平台/生态的依赖"
  },

  "policy_analysis": {
    "policy_alignment": "强力支持|温和支持|中性|温和收紧|强力收紧",
    "aligned_policies": ["新质生产力", "国产替代", "数字经济", "双碳", "专精特新", "信创", "设备更新"],
    "policy_support_signals": [
      "政府补贴描述",
      "税收优惠描述",
      "国家/地方项目承担",
      "专精特新小巨人/制造业单项冠军等资质"
    ],
    "regulatory_risk": "高|中|低",
    "regulatory_risk_detail": "监管风险具体说明"
  },

  "governance_analysis": {
    "controller_stability": "稳定|一般|不稳定",
    "controller_name": "实际控制人",
    "pledge_ratio_estimate": "质押比例估算",
    "recent_trading": "近半年增减持情况",
    "governance_violations": ["历史违规记录,如有"],
    "litigation_risk": "高|中|低",
    "strategy_stability": "稳定|频繁变动",
    "strategic_execution": "过往战略目标达成情况评价"
  },

  "risk_matrix": [
    {"risk_type": "技术路线风险", "level": "高|中|低", "description": "具体说明"},
    {"risk_type": "供应链断供风险", "level": "高|中|低", "description": "具体说明"},
    {"risk_type": "订单/客户集中度风险", "level": "高|中|低", "description": "具体说明"},
    {"risk_type": "政策监管风险", "level": "高|中|低", "description": "具体说明"},
    {"risk_type": "核心人才流失风险", "level": "高|中|低", "description": "具体说明"},
    {"risk_type": "知识产权/诉讼风险", "level": "高|中|低", "description": "具体说明"}
  ],

  "esg_summary": {
    "environmental_risk": "高|中|低",
    "social_risk": "高|中|低",
    "governance_risk": "高|中|低",
    "esg_incidents": ["重大ESG负面事件,如有"]
  },

  "market_behavior_analysis": {
    "price_trend": "上涨|震荡|下跌",
    "price_trend_detail": "近期价格趋势描述，如：'近15日高位震荡，未有效突破前高'",
    "volume_ratio_signal": "放量|缩量|正常",
    "volume_ratio_detail": "量比含义描述，如：'量比1.8，温和放量，市场关注度提升'",
    "weekly_ma7_position": "价格在7周均线上方|下方|交叉",
    "weekly_ma7_detail": "与7周均线关系描述及中期趋势含义",
    "shareholder_signal": "净增持|净减持|无明显动作",
    "shareholder_detail": "近期股东增减持情况及信号解读，如：'管理层近3个月累计增持约50万股，看多信号'",
    "overall_market_sentiment": "偏多|中性|偏空",
    "market_sentiment_basis": "综合量价筹码判断依据"
  },

  "growth_catalysts": [
    {
      "catalyst": "催化剂描述",
      "timeline": "预期时间",
      "probability": "高|中|低"
    }
  ],

  "comprehensive_assessment": {
    "overall_health": "高风险趋势|中风险趋势|低风险趋势",
    "top_advantages": ["优势1", "优势2"],
    "top_risks": ["风险1", "风险2"],
    "investment_suggestion": "看好|中性|谨慎",
    "suggestion_basis": "核心结论依据"
  }
}"""


def _repair_json(s: str) -> dict | None:
    """尝试修复被截断的JSON"""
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
    """从模型返回文本中提取JSON"""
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


def _build_payload(comprehensive_data: dict) -> dict:
    """从全面数据中提炼基本面分析所需的精简载荷（非财务，含市场行为）"""
    stock_info = comprehensive_data.get("stock_info", {})
    business = comprehensive_data.get("business", {})
    technology = comprehensive_data.get("technology", {})
    customers = comprehensive_data.get("customers_orders", {})
    supply_chain = comprehensive_data.get("supply_chain", {})
    policy = comprehensive_data.get("policy", {})
    governance = comprehensive_data.get("governance", {})
    esg = comprehensive_data.get("esg", {})
    mkt = comprehensive_data.get("market_behavior", {})

    # 日线数据只取最近15条，避免 payload 过大
    daily_data = mkt.get("daily_data", [])
    daily_recent = daily_data[-15:] if isinstance(daily_data, list) else []

    return {
        "stock_info": {
            "ts_code": stock_info.get("ts_code"),
            "name": stock_info.get("name"),
            "industry": stock_info.get("industry"),
            "market": stock_info.get("market"),
        },
        "business": {
            "description": business.get("description", ""),
            "main_products": business.get("main_products", []),
            "business_lines": business.get("business_lines", []),
            "business_model": business.get("business_model", ""),
            "market_position": business.get("market_position", ""),
            "regional_presence": business.get("regional_presence", []),
        },
        "technology": {
            "key_technologies": technology.get("key_technologies", []),
            "patents": technology.get("patents", {}),
            "rnd_headcount": technology.get("rnd_headcount"),
            "rnd_ratio_estimate": technology.get("rnd_ratio_estimate"),
            "tech_independence": technology.get("tech_independence", ""),
            "import_substitution": technology.get("import_substitution", False),
        },
        "customers_orders": {
            "customer_structure": customers.get("customer_structure", []),
            "key_customers": customers.get("key_customers", []),
            "order_visibility": customers.get("order_visibility", ""),
            "order_acquisition": customers.get("order_acquisition_mode", ""),
            "contract_type": customers.get("contract_type", []),
        },
        "supply_chain": {
            "upstream": supply_chain.get("upstream", {}),
            "key_suppliers": supply_chain.get("key_suppliers", []),
            "production_bottleneck": supply_chain.get("production_bottleneck", ""),
            "outsourcing": supply_chain.get("outsourcing", {}),
        },
        "policy": {
            "policy_alignment": policy.get("alignment", ""),
            "support_programs": policy.get("support_programs", []),
            "regulatory_risk": policy.get("regulatory_risk", ""),
        },
        "governance": {
            "controller": governance.get("controller", {}),
            "pledge_info": governance.get("pledge", {}),
            "recent_trading": governance.get("recent_shareholding_change", []),
            "violations": governance.get("violations", []),
            "strategy": governance.get("strategy_stability", ""),
        },
        "esg": {
            "environmental": esg.get("environmental", {}),
            "social": esg.get("social", {}),
            "governance": esg.get("governance", {}),
        },
        "market_behavior": {
            "latest_price": mkt.get("latest_price"),
            "volume_ratio": mkt.get("volume_ratio"),
            "daily_data_recent15": daily_recent,
            "weekly_ma7": mkt.get("weekly_ma7", []),
            "shareholder_trade": mkt.get("shareholder_trade", []),
        },
    }


def _save(ts_code: str, comprehensive_data: dict, ai_result: dict, valuation: dict) -> str:
    """保存分析结果到本地"""
    os.makedirs(RESULTS_DIR, exist_ok=True)
    code = ts_code.replace(".", "")
    filename = f"{code}_fundamental_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    path = os.path.join(RESULTS_DIR, filename)
    stock_info = comprehensive_data.get("stock_info", {})
    output = {
        "ts_code": ts_code,
        "generated_at": datetime.now().isoformat(),
        "stock_name": stock_info.get("name"),
        "industry": stock_info.get("industry"),
        "valuation_metrics": valuation,
        "comprehensive_data": comprehensive_data,
        "ai_analysis": ai_result,
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(f"✓ 公司基本面分析结果已保存: {path}")
    return path


def analyze_company_fundamental(ts_code: str) -> dict:
    """
    公司基本面分析入口（非财务维度）

    调用 get_stock_comprehensive_data 获取公司全面数据（业务、技术、订单、供应链、政策、治理、ESG等），
    交由大模型进行结构化分析，返回包含原始综合数据与 AI 分析结果的完整字典。

    :param ts_code: 股票代码，如 '300750.SZ'
    :return: {
        "stock_info": ...,
        "comprehensive_data": <get_stock_comprehensive_data 的完整返回>,
        "ai_analysis": <大模型分析结果>
    }（同时写入本地 JSON 文件）
    """
    print(f"\n[公司基本面分析] 开始获取 {ts_code} 综合数据...")

    # 调用 comprehensive 模块获取全面数据
    comprehensive_data = get_stock_comprehensive_data(ts_code, save_to_disk=False)
    if not comprehensive_data:
        return {"error": f"无法获取 {ts_code} 的综合数据"}

    stock_info = comprehensive_data.get("stock_info", {})
    name = stock_info.get("name", ts_code)
    industry = stock_info.get("industry", "未知")
    print(f"[公司基本面分析] {name} · {industry}，调用大模型进行非财务维度分析...")

    print(f"[公司基本面分析] 获取估值指标...")
    try:
        valuation = get_stock_valuation_metrics(ts_code)
    except Exception as e:
        print(f"[公司基本面分析] 估值指标获取失败: {e}")
        valuation = {}

    # 构建精简载荷
    payload = _build_payload(comprehensive_data)

    # 调用大模型
    raw_text = chat(
        prompt=(
            f"请对以下股票进行公司基本面分析（仅非财务维度）：\n\n"
            f"{json.dumps(payload, ensure_ascii=False, indent=2)}"
        ),
        system=SYSTEM_PROMPT,
    )

    # 解析 JSON
    try:
        ai_result = _extract_json(raw_text)
    except json.JSONDecodeError:
        print("⚠️  JSON 解析失败，返回原始文本")
        ai_result = {"raw_response": raw_text, "error": "JSON解析失败"}

    # 保存结果
    _save(ts_code, comprehensive_data, ai_result, valuation)

    return {
        "stock_info": stock_info,
        "comprehensive_data": comprehensive_data,
        "valuation_metrics": valuation,
        "ai_analysis": ai_result,
    }


if __name__ == "__main__":
    import sys as _sys
    code = _sys.argv[1] if len(_sys.argv) > 1 else "300750.SZ"
    result = analyze_company_fundamental(code)
    print("\n===== 公司基本面分析结果 =====")
    print(json.dumps(result, ensure_ascii=False, indent=2))
