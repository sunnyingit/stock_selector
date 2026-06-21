"""
AI 财务报表估值分析
调用 get_complete_financial_report 获取原始财务数据，交由大模型解读，
对股价进行合理估值，并分析最新财报的利好与利空信号。

使用前确保设置环境变量：
    export DEEPSEEK_API_KEY="your_key_here"

用法：
    from llm.stock.financial_ai_analysis import analyze_financial_ai
    result = analyze_financial_ai("600519.SH", current_price=1800.0)
"""

import json
import os
import re
import sys
from datetime import datetime

# 路径：scripts/llm/stock/ → scripts/
_SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _SCRIPTS_DIR)

from stock_info.financial import get_complete_financial_report  # noqa: E402
from stock_info.market import get_stock_valuation_metrics       # noqa: E402
from llm.model.deepseek import chat                             # noqa: E402

RESULTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "financial_results")

# ─────────────────────────────────────────────────────────────────────────────
# System Prompt
# ─────────────────────────────────────────────────────────────────────────────
SYSTEM_PROMPT = """你是一位拥有15年以上经验的A股资深基本面研究员，曾任职于顶级券商研究所，专精于财务报表深度解读、DCF/PE/PB/PEG多维估值建模，以及重大财报催化事件的挖掘。

你的核心任务：
1. 先判断行业属性，选择适配的主导估值方法，再进行多维估值分析；
2. 基于最新财务报表，像真正的卖方分析师一样深挖利好信号与潜在风险；
3. 识别利润含金量，区分经营性利润与一次性损益；
4. 给出可操作的投资建议，并锚定核心数据作为跟踪验证指标。

用户将提供：
- 股票基本信息（行业、上市日期等）
- 最近4个季度的财务三张表（利润表、资产负债表、现金流量表）
- 关键财务指标（ROE、毛利率、净利率、负债率等）
- 实时市场估值数据（market_valuation）：包含最新价格、PE(TTM)、PB、ROE、总市值、52周高低、股息率、换手率等；请优先以此作为估值分析的基准数据

【分析框架】

**Step 1：行业属性判断与估值方法选择**
在进行任何估值计算前，先判断行业属性，声明主导估值方法与辅助方法：
- 银行/保险/券商：PB为主，PE参考，DCF不适用
- 消费/医药/品牌：PE+PEG为主，PB辅助
- 重资产/周期（钢铁/煤炭/化工）：PB+EV/EBITDA为主，PE参考（周期顶部PE失真）
- 成长科技/互联网：PEG+DCF为主，PE参考意义有限
- 公用事业/REITs：股息率+DCF为主
不适用的方法须在对应字段注明"不适用（原因）"，禁止强行套用。

**Step 2：盈利预测（目标价测算的前置步骤）**
基于历史增速与趋势，给出未来1年的盈利预测，包含：
- 营收增速假设及理由
- 净利润增速假设及理由
- 预测净利润绝对值
目标价必须基于此预测数字计算，不得使用无数字锚定的泛泛估值描述。

**Step 3：估值分析**
基于Step 1选定的主导方法，结合Step 2的盈利预测，进行估值判断。

**Step 4：利润质量评估（核心新增）**
识别利润中的水分：
- 一次性损益（资产处置、政府补贴、投资收益）占净利润比例
- 经营性现金流/净利润比值（<0.8则警惕利润虚胖）
- 关联交易占营收比例（>20%需重点说明）
- 收入确认政策是否激进（预收款变化、应收账款周转率趋势）

**Step 5：财报信号挖掘**
利好信号重点关注：
- 营收/利润超预期增长，尤其是加速拐点
- 毛利率提升（定价权增强或成本改善）
- 经营性现金流大于净利润（利润含金量高）
- ROE持续提升且负债率稳健
- 研发费用高增长（科技股未来弹性增大）
- 应收账款减少而营收增加（回款质量改善）
- 分红提升或回购计划

利空信号重点关注：
- 营收/利润低于预期或环比大幅下滑
- 毛利率下降（价格战/成本上涨）
- 经营性现金流持续小于净利润
- 应收账款增速显著快于营收增速
- 商誉/存货大幅增加
- 资产负债率快速攀升
- 递延收益或预收款锐减
- 少数股东权益异常增加

**请只返回如下JSON结构，不要输出任何多余文字：**

{
  "stock_name": "股票名称",
  "ts_code": "股票代码",
  "industry": "所属行业",
  "analysis_date": "分析日期 YYYY-MM-DD",
  "current_price": 当前价格（数字，若未提供则为null）,
  "overall_rating": "强烈推荐 | 推荐 | 中性 | 回避 | 强烈回避",
  "confidence": 0.0~1.0,
  "summary": "一句话核心诊断，须包含：估值水平+盈利质量+核心驱动或风险。例如：'业绩高增长叠加现金流改善，当前PE处于历史底部区间，一次性损益占比低、利润质量扎实，具备明显安全边际。'",

  "valuation_method_selection": {
    "industry_type": "银行/保险|消费/医药|重资产/周期|成长科技|公用事业|其他",
    "primary_method": "主导估值方法（PE|PB|PEG|DCF|EV_EBITDA|股息率）",
    "secondary_method": "辅助估值方法",
    "excluded_methods": [
      {"method": "不适用的方法名称", "reason": "不适用原因"}
    ],
    "selection_rationale": "选择依据说明"
  },

  "earnings_forecast": {
    "revenue_growth_assumption": "营收增速假设，如：'预计2025年营收增速15%，基于在手订单充足及行业景气度维持'",
    "net_profit_growth_assumption": "净利润增速假设，如：'预计净利润增速20%，毛利率企稳叠加费用率改善'",
    "forecast_net_profit": 预测净利润绝对值（亿元，数字）,
    "forecast_basis": "预测依据的核心假设，须引用具体历史数据"
  },

  "valuation": {
    "pe_analysis": {
      "current_pe": 当前市盈率（数字或null）,
      "industry_avg_pe": "行业平均PE估计（如：'25~35倍'）",
      "historical_pe_range": "历史PE区间估计（如：'20~60倍'）",
      "pe_conclusion": "低估|合理|高估|不适用",
      "pe_interpretation": "须说明PE适用性；若不适用注明原因。适用时结合行业与成长性说明是否合理。"
    },
    "pb_analysis": {
      "current_pb": 当前市净率（数字或null）,
      "pb_conclusion": "低估|合理|高估|不适用",
      "pb_interpretation": "结合ROE水平解读PB合理性；若不适用注明原因。"
    },
    "peg_analysis": {
      "net_profit_growth_rate": 净利润同比增速（百分比数字或null）,
      "estimated_peg": PEG估算值（数字或null）,
      "peg_conclusion": "低估|合理|高估|不适用",
      "peg_interpretation": "须基于earnings_forecast的增速数字计算；若不适用注明原因。"
    },
    "dcf_logic": "基于自由现金流趋势的定性DCF推演；若不适用（如周期股、亏损股）注明原因。",
    "target_price_range": {
      "low": 目标价下限（数字）,
      "high": 目标价上限（数字）,
      "basis": "必须引用earnings_forecast中的预测净利润和具体PE/PB倍数计算，例如：'基于预测2025年净利润50亿，给予主导方法PE 25~35倍，对应目标价XX~XX元。'"
    },
    "safety_margin": "当前价格与目标价区间的折溢价分析。"
  },

  "latest_report": {
    "report_period": "最新财报期（如：'2024年三季报'）",
    "highlights": {
      "revenue": "营业收入关键数据与同比增速点评",
      "net_profit": "归母净利润关键数据与同比增速点评",
      "gross_margin": "毛利率水平与趋势点评",
      "cash_flow_quality": "经营现金流与净利润对比，判断利润含金量",
      "roe_trend": "ROE趋势点评，判断盈利能力是否可持续"
    }
  },

  "earnings_quality": {
    "non_recurring_ratio": "一次性损益占净利润比例，如：'政府补贴+资产处置收益合计占净利润18%，需关注持续性'",
    "cash_profit_ratio": "经营现金流/净利润比值及解读，如：'0.92，略低于1，利润含金量基本正常'",
    "related_party_ratio": "关联交易占营收比例及风险评估，如：'关联交易占营收8%，在合理范围内'",
    "revenue_recognition_risk": "收入确认激进程度评估，结合预收款变化与应收账款周转率趋势",
    "quality_conclusion": "利润质量综合结论：高质量|中等质量|存疑，需关注|警示"
  },

  "bull_signals": [
    {
      "rank": 重要性排序（1最重要）,
      "signal": "具体利好信号描述，直接引用财报数据",
      "category": "盈利增长|现金流改善|估值修复|毛利提升|ROE提升|研发驱动|股东回报|其他",
      "impact": "高|中|低",
      "data_support": "支撑该判断的关键财务数据"
    }
  ],

  "bear_signals": [
    {
      "rank": 重要性排序（1最重要）,
      "signal": "具体利空信号描述，直接引用财报数据",
      "category": "业绩不及预期|现金流恶化|负债攀升|毛利下降|应收风险|存货风险|利润质量|其他",
      "impact": "高|中|低",
      "data_support": "支撑该判断的关键财务数据"
    }
  ],

  "top3_signals": {
    "most_important_bull": "最值得关注的利好信号（引用bull_signals中rank=1的核心结论）",
    "most_important_bear": "最值得警惕的利空信号（引用bear_signals中rank=1的核心结论）",
    "decisive_factor": "当前影响股价走势的最关键决定因素"
  },

  "financial_quality_score": {
    "score": 0~100,
    "dimensions": {
      "profitability": "盈利能力评分与说明（0~25分）",
      "growth": "成长性评分与说明（0~25分）",
      "cash_flow": "现金流质量评分与说明（0~25分）",
      "balance_sheet": "资产负债表健康度评分与说明（0~25分）"
    },
    "earnings_quality_adjustment": "基于earnings_quality的调整说明，如：'一次性损益占比18%，现金流比值0.92，综合下调3分'",
    "conclusion": "财务质量综合结论"
  },

  "key_tracking_metrics": [
    {
      "metric": "需要持续跟踪的核心指标",
      "current_value": "当前值",
      "threshold": "关键阈值/预警线",
      "direction": "需要向上突破|需要保持|不能跌破",
      "verify_timing": "下季度财报|半年报|年报|月度数据"
    }
  ],

  "investment_suggestion": {
    "action": "买入|加仓|持有|观望|减仓|卖出",
    "reason": "2~3句直接关联财报数据、利润质量与估值的操作建议，须引用具体数字。",
    "position_advice": "仓位建议，如：'可配置不超过总仓位20%，分2~3批建仓'",
    "stop_loss": "止损/止盈信号，须关联key_tracking_metrics中的具体指标与阈值。"
  },

  "risk_disclaimer": "风险提示，说明本分析基于历史财报数据，市场存在不确定性，不构成投资建议。"
}"""


# ─────────────────────────────────────────────────────────────────────────────
# JSON 修复与提取（与 money_flow_analysis 保持一致）
# ─────────────────────────────────────────────────────────────────────────────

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


# ─────────────────────────────────────────────────────────────────────────────
# 数据预处理：提炼关键财务摘要，避免 Token 浪费
# ─────────────────────────────────────────────────────────────────────────────

def _build_analysis_payload(
    raw: dict,
    current_price: float | None,
    valuation_metrics: dict | None = None,
) -> dict:
    """
    从完整财务报告中提炼 LLM 分析所需的精简载荷。
    过滤掉冗余字段，保留最近 4 个报告期数据，并注入当前价格与实时估值指标。
    """
    stock_info  = raw.get("stock_info", {})
    fin_stmts   = raw.get("financial_statements", {})
    analysis    = raw.get("analysis", {})
    disclosure  = raw.get("disclosure_info", [])

    def _latest_n(records: list, n: int = 4) -> list:
        sorted_records = sorted(
            [r for r in records if r.get("report_period")],
            key=lambda x: x["report_period"],
            reverse=True,
        )
        return sorted_records[:n]

    latest_disclosures = sorted(
        [d for d in disclosure if d.get("ann_date")],
        key=lambda x: x.get("ann_date", ""),
        reverse=True,
    )[:2]

    # 实时市场估值摘要（只保留对分析有用的字段，过滤 None 值）
    vm_summary = None
    if valuation_metrics:
        vm = valuation_metrics
        vm_summary = {k: v for k, v in {
            "trade_date":    vm.get("trade_date"),
            "latest_price":  vm.get("latest_price"),
            "pct_chg":       vm.get("pct_chg"),
            "pe_ttm":        vm.get("pe_ttm"),
            "pb":            vm.get("pb"),
            "roe":           vm.get("roe"),
            "roe_ttm":       vm.get("roe_ttm"),
            "total_mv_yi":   round(vm["total_mv"], 2) if vm.get("total_mv") is not None else None,
            "circ_mv_yi":    round(vm["circ_mv"], 2) if vm.get("circ_mv") is not None else None,
            "dv_ttm":        vm.get("dv_ttm"),
            "turnover_rate": vm.get("turnover_rate"),
            "volume_ratio":  vm.get("volume_ratio"),
            "high_52w":      vm.get("high_52w"),
            "low_52w":       vm.get("low_52w"),
            "pct_from_high": vm.get("pct_from_high"),
            "pct_from_low":  vm.get("pct_from_low"),
        }.items() if v is not None}

    payload = {
        "stock_info": {
            "ts_code":   stock_info.get("ts_code"),
            "name":      stock_info.get("name"),
            "industry":  stock_info.get("industry"),
            "market":    stock_info.get("market"),
            "list_date": stock_info.get("list_date"),
        },
        "current_price": current_price,
        "market_valuation": vm_summary,
        "analysis_time": raw.get("analysis_time"),
        "latest_disclosures": latest_disclosures,
        "income_statements":   _latest_n(fin_stmts.get("income", [])),
        "balance_sheets":      _latest_n(fin_stmts.get("balance", [])),
        "cash_flow_statements": _latest_n(fin_stmts.get("cashflow", [])),
        "financial_indicators": _latest_n(fin_stmts.get("indicator", [])),
        "analysis_summary": {
            "key_metrics":       analysis.get("key_metrics", {}),
            "revenue_trend":     analysis.get("financial_trend", {}).get("revenue_trend", []),
            "net_profit_trend":  analysis.get("financial_trend", {}).get("net_profit_trend", []),
            "eps_trend":         analysis.get("financial_trend", {}).get("eps_trend", []),
        },
    }
    return payload


# ─────────────────────────────────────────────────────────────────────────────
# 原始财务数据提取：最新财报 + 披露历史
# ─────────────────────────────────────────────────────────────────────────────

def _yi(val) -> float | None:
    """将元转为亿元，保留 2 位小数"""
    if val is None:
        return None
    try:
        return round(float(val) / 1e8, 2)
    except (TypeError, ValueError):
        return None


def _build_raw_financials(raw: dict) -> dict:
    """
    从 get_complete_financial_report 的原始数据中提取最新一期财报的关键指标
    和历史披露记录，结构与前端展示格式对齐。
    """
    fin = raw.get("financial_statements", {})
    disclosure = raw.get("disclosure_info", [])

    # ── 最新一期利润表 ────────────────────────────────────────────────────────
    income_list = sorted(
        [r for r in fin.get("income", []) if r.get("report_period")],
        key=lambda x: x["report_period"],
        reverse=True,
    )
    latest_income = income_list[0] if income_list else {}
    period = latest_income.get("report_period", "")

    # 推导报告期描述（与 financial.py 的 get_report_desc 逻辑一致）
    def _desc(p: str) -> str:
        if not p or len(p) < 8:
            return p
        md = p[4:8]
        if md == "1231": return f"{p[:4]}年报"
        if md == "0630": return f"{p[:4]}半年报"
        if md == "0930": return f"{p[:4]}三季报"
        if md == "0331": return f"{p[:4]}一季报"
        return f"{p[:4]}财报"

    income_summary = {
        "total_revenue_yi":      _yi(latest_income.get("total_revenue")),
        "operate_profit_yi":     _yi(latest_income.get("operate_profit")),
        "net_profit_yi":         _yi(latest_income.get("net_profit")),
        "net_profit_parent_yi":  _yi(latest_income.get("net_profit_parent")),
        "basic_eps":             latest_income.get("basic_eps"),
        "diluted_eps":           latest_income.get("diluted_eps"),
    }

    # ── 历史披露记录（最近 6 条）──────────────────────────────────────────────
    disc_sorted = sorted(
        [d for d in disclosure if d.get("ann_date")],
        key=lambda x: x.get("ann_date", ""),
        reverse=True,
    )[:6]

    def _days_from_end(period: str, ann: str) -> int | None:
        try:
            from datetime import date
            p = date(int(period[:4]), int(period[4:6]), int(period[6:8]))
            a = date(int(ann[:4]), int(ann[4:6]), int(ann[6:8]))
            return (a - p).days
        except Exception:
            return None

    def _fmt_date(d8: str) -> str:
        """将 20260416 格式化为 2026-04-16"""
        if d8 and len(d8) == 8:
            return f"{d8[:4]}-{d8[4:6]}-{d8[6:8]}"
        return d8

    disclosure_history = [
        {
            "report_period": d.get("report_period", ""),
            "report_desc":   d.get("report_desc") or _desc(d.get("report_period", "")),
            "ann_date":      _fmt_date(d.get("ann_date", "")),
            "days_from_end": _days_from_end(d.get("report_period", ""), d.get("ann_date", "")),
        }
        for d in disc_sorted
    ]

    return {
        "report_period": period,
        "report_desc":   _desc(period),
        "income":        income_summary,
        "disclosure_history": disclosure_history,
    }


# ─────────────────────────────────────────────────────────────────────────────
# 结果持久化
# ─────────────────────────────────────────────────────────────────────────────

def _save(ts_code: str, raw_data: dict, ai_result: dict,
          current_price: float | None, latest_financials: dict,
          valuation_metrics: dict | None = None) -> str:
    """将 AI 分析结果与原始摘要一并保存为 JSON 文件"""
    os.makedirs(RESULTS_DIR, exist_ok=True)
    code = ts_code.replace(".", "")
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filename = f"{code}_ai_financial_{timestamp}.json"
    path = os.path.join(RESULTS_DIR, filename)

    stock_info = raw_data.get("stock_info", {})
    output = {
        "ts_code":           ts_code,
        "generated_at":      datetime.now().isoformat(),
        "stock_name":        stock_info.get("name"),
        "industry":          stock_info.get("industry"),
        "current_price":     current_price,
        "raw_analysis_time": raw_data.get("analysis_time"),
        "valuation_metrics": valuation_metrics,
        "latest_financials": latest_financials,
        "ai_analysis":       ai_result,
    }

    with open(path, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(f"✓ AI财务分析结果已保存: {path}")
    return path


# ─────────────────────────────────────────────────────────────────────────────
# 控制台友好打印
# ─────────────────────────────────────────────────────────────────────────────

def _print_summary(result: dict) -> None:
    """在控制台打印 AI 分析摘要"""
    ai = result.get("ai_analysis", result)  # 兼容直接传 ai_result 的场景

    print("\n" + "=" * 70)
    print(f"【AI财务估值分析报告】{ai.get('stock_name', '')}({ai.get('ts_code', '')})")
    print("=" * 70)

    print(f"\n📌 综合评级  : {ai.get('overall_rating', 'N/A')}  "
          f"(置信度: {ai.get('confidence', 'N/A')})")
    print(f"💡 核心诊断  : {ai.get('summary', 'N/A')}")

    # 估值部分
    valuation = ai.get("valuation", {})
    target = valuation.get("target_price_range", {})
    if target:
        print(f"\n📊 目标价区间: {target.get('low', 'N/A')} ~ {target.get('high', 'N/A')} 元")
        print(f"   安全边际  : {valuation.get('safety_margin', 'N/A')}")

    pe = valuation.get("pe_analysis", {})
    if pe:
        print(f"\n   PE 估值   : {pe.get('pe_conclusion', 'N/A')}  "
              f"（当前PE: {pe.get('current_pe', 'N/A')}，"
              f"行业均值: {pe.get('industry_avg_pe', 'N/A')}）")

    # 财务质量评分
    fq = ai.get("financial_quality_score", {})
    if fq:
        print(f"\n⭐ 财务质量评分: {fq.get('score', 'N/A')}/100  —— {fq.get('conclusion', '')}")

    # 利好信号
    bulls = ai.get("bull_signals", [])
    if bulls:
        print(f"\n🟢 利好信号 ({len(bulls)} 条):")
        for b in bulls:
            impact_icon = {"高": "🔴", "中": "🟡", "低": "⚪"}.get(b.get("impact", ""), "•")
            print(f"   {impact_icon} [{b.get('category', '')}] {b.get('signal', '')}")

    # 利空信号
    bears = ai.get("bear_signals", [])
    if bears:
        print(f"\n🔴 利空信号 ({len(bears)} 条):")
        for b in bears:
            impact_icon = {"高": "🔴", "中": "🟡", "低": "⚪"}.get(b.get("impact", ""), "•")
            print(f"   {impact_icon} [{b.get('category', '')}] {b.get('signal', '')}")

    # 投资建议
    suggestion = ai.get("investment_suggestion", {})
    if suggestion:
        print(f"\n💼 操作建议  : {suggestion.get('action', 'N/A')}")
        print(f"   理由      : {suggestion.get('reason', 'N/A')}")
        print(f"   仓位建议  : {suggestion.get('position_advice', 'N/A')}")
        print(f"   止损信号  : {suggestion.get('stop_loss', 'N/A')}")

    print("\n" + "=" * 70)
    print(f"⚠️  {ai.get('risk_disclaimer', '本报告仅供参考，不构成投资建议。')}")
    print("=" * 70 + "\n")


# ─────────────────────────────────────────────────────────────────────────────
# 主入口
# ─────────────────────────────────────────────────────────────────────────────

def analyze_financial_ai(
    ts_code: str,
    current_price: float | None = None,
    use_cache: bool = True,
    cache_days: int = 7,
    print_report: bool = True,
) -> dict:
    """
    AI 财务报表估值分析入口。

    :param ts_code:       股票代码，如 '600519.SH'
    :param current_price: 当前市场价格（元），用于估值计算；若为 None 则模型自行估算
    :param use_cache:     是否使用财务数据缓存（默认开启）
    :param cache_days:    缓存有效期天数（默认 7 天）
    :param print_report:  是否在控制台打印摘要（默认开启）
    :return: AI 分析结果 dict（同时写入本地 JSON 文件）
    """
    print(f"\n[AI财务分析] 开始获取 {ts_code} 财务报表数据...")

    # Step 1：获取完整财务报告（含缓存）
    raw = get_complete_financial_report(
        ts_code,
        use_cache=use_cache,
        cache_days=cache_days,
        save_to_disk=False,
    )
    if not raw:
        return {"error": f"无法获取 {ts_code} 的财务报表数据"}

    # Step 2：获取实时市场估值指标（PE/PB/ROE/市值等）
    print("[AI财务分析] 获取实时市场估值指标...")
    try:
        vm = get_stock_valuation_metrics(ts_code)
    except Exception as e:
        print(f"⚠ 估值指标获取失败，跳过: {e}")
        vm = None

    # 若调用方未传入 current_price，优先用实时行情的最新价
    if current_price is None and vm and vm.get("latest_price") is not None:
        current_price = vm["latest_price"]
        print(f"[AI财务分析] 自动使用实时最新价: {current_price}")

    # Step 3：提取原始财报数据 + 精简 LLM 载荷
    print("[AI财务分析] 财务数据获取完成，构建分析载荷...")
    latest_financials = _build_raw_financials(raw)
    payload = _build_analysis_payload(raw, current_price, valuation_metrics=vm)

    # Step 4：调用大模型
    print("[AI财务分析] 调用大模型进行估值与财报解读...")
    price_hint = f"（当前市场价格：{current_price} 元）" if current_price else "（当前市场价格未提供，请基于财务数据推算合理估值区间）"
    user_prompt = (
        f"请对以下股票进行全面的财务估值分析与财报利好/利空挖掘{price_hint}：\n\n"
        f"{json.dumps(payload, ensure_ascii=False, indent=2)}"
    )

    raw_text = chat(
        prompt=user_prompt,
        system=SYSTEM_PROMPT,
    )

    # Step 5：解析 JSON
    try:
        ai_result = _extract_json(raw_text)
    except json.JSONDecodeError:
        print("⚠️  JSON 解析失败，返回原始文本")
        ai_result = {"raw_response": raw_text}

    # Step 6：持久化
    saved_path = _save(ts_code, raw, ai_result, current_price, latest_financials, valuation_metrics=vm)

    # Step 7：控制台打印
    if print_report:
        _print_summary({"ai_analysis": ai_result})

    # Step 8：组合返回值
    return {
        "latest_financials":  latest_financials,
        "valuation_metrics":  vm,
        "ai_analysis":        ai_result,
        "_saved_path":        saved_path,
    }


# ─────────────────────────────────────────────────────────────────────────────
# CLI 快捷入口
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys as _sys

    # 用法：python financial_ai_analysis.py 600519.SH 1800.0
    code  = _sys.argv[1] if len(_sys.argv) > 1 else "600519.SH"
    price = float(_sys.argv[2]) if len(_sys.argv) > 2 else None

    result = analyze_financial_ai(code, current_price=price)

    print("\n===== AI 财务分析原始结果 =====")
    print(json.dumps(result, ensure_ascii=False, indent=2))
