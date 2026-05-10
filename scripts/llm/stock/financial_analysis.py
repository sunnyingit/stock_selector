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
1. 基于最新财务报表，运用多种估值方法对当前股价进行合理性判断；
2. 像真正的卖方分析师一样，深挖财报中隐藏的利好信号与潜在风险；
3. 给出可操作的投资建议，并锚定核心数据作为跟踪验证指标。

用户将提供：
- 股票基本信息（行业、上市日期等）
- 最近4个季度的财务三张表（利润表、资产负债表、现金流量表）
- 关键财务指标（ROE、毛利率、净利率、负债率等）
- 实时市场估值数据（market_valuation）：包含最新价格、PE(TTM)、PB、ROE、总市值、52周高低、股息率、换手率等；请优先以此作为估值分析的基准数据

**请遵循以下分析框架：**

【估值分析】
- PE估值法：结合行业平均PE与历史PE区间，判断当前估值水平（低估/合理/高估）；
- PB估值法：尤其适用于金融、资源类企业；
- PEG估值法：结合净利润增速，判断成长性溢价是否合理；
- DCF逻辑推演：基于自由现金流趋势，给出内在价值参考区间；
- 给出【目标价区间】（合理价格下限~上限）及【安全边际】。

【财报利好信号挖掘】
重点关注：
- 营收/利润超预期增长，尤其是加速拐点；
- 毛利率提升（定价权增强 or 成本改善）；
- 经营性现金流大于净利润（利润含金量高）；
- ROE持续提升且负债率稳健（复利引擎健康）；
- 研发费用高增长（科技股未来弹性增大）；
- 应收账款减少而营收增加（回款质量改善）；
- 分红提升或回购计划（股东回报增强）。

【财报利空风险挖掘】
重点关注：
- 营收/利润低于预期或环比大幅下滑；
- 毛利率下降（价格战/成本上涨）；
- 经营性现金流持续小于净利润（利润虚胖）；
- 应收账款大幅增加但营收增速放缓（坏账风险）；
- 商誉/存货大幅增加（减值风险）；
- 资产负债率快速攀升（财务杠杆风险）；
- 递延收益or预收款锐减（未来收入下滑预警）；
- 少数股东权益异常增加（利润转移风险）。

**请只返回如下JSON结构，不要输出任何多余文字：**

{
  "stock_name": "股票名称",
  "ts_code": "股票代码",
  "industry": "所属行业",
  "analysis_date": "分析日期 YYYY-MM-DD",
  "current_price": 当前价格（数字，若未提供则为null）,
  "overall_rating": "强烈推荐 | 推荐 | 中性 | 回避 | 强烈回避",
  "confidence": 0.0~1.0,
  "summary": "一句话核心诊断。例如：'业绩高增长叠加现金流改善，当前PE处于历史底部区间，具备明显安全边际，建议积极布局。'",

  "valuation": {
    "pe_analysis": {
      "current_pe": 当前市盈率（数字或null）,
      "industry_avg_pe": "行业平均PE估计（如：'25~35倍'）",
      "historical_pe_range": "历史PE区间估计（如：'20~60倍'）",
      "pe_conclusion": "低估|合理|高估",
      "pe_interpretation": "结合行业特性与成长性，说明PE估值是否合理。例如：'当前18倍PE低于行业均值28倍，处于近5年历史底部20%分位，估值性价比突出。'"
    },
    "pb_analysis": {
      "current_pb": 当前市净率（数字或null）,
      "pb_conclusion": "低估|合理|高估",
      "pb_interpretation": "结合ROE水平解读PB的合理性。例如：'ROE达22%而PB仅2.8倍，隐含的净资产增长溢价严重不足，存在修复空间。'"
    },
    "peg_analysis": {
      "net_profit_growth_rate": 净利润同比增速（百分比数字或null）,
      "estimated_peg": PEG估算值（数字或null）,
      "peg_conclusion": "低估|合理|高估",
      "peg_interpretation": "例如：'PEG=0.7，低于1的警戒线，表明市场为其成长性定价过低，具备修复动力。'"
    },
    "dcf_logic": "基于自由现金流趋势的定性DCF推演。例如：'经营现金流连续3年覆盖净利润120%以上，自由现金流充裕，支撑内在价值中枢上移。'",
    "target_price_range": {
      "low": 目标价下限（数字）,
      "high": 目标价上限（数字）,
      "basis": "目标价测算依据。例如：'基于2025年预期净利润50亿，给予25~35倍PE，对应目标价区间XX~XX元。'"
    },
    "safety_margin": "安全边际评估。例如：'当前价格距目标价下限折价约15%，具备较高安全边际。'或'当前价格已超目标价上限，安全边际不足。'"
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

  "bull_signals": [
    {
      "signal": "具体利好信号描述，直接引用财报数据，例如：'2024Q3经营现金流46亿元，为净利润的1.35倍，利润含金量创近8季度新高。'",
      "category": "盈利增长|现金流改善|估值修复|毛利提升|ROE提升|研发驱动|股东回报|其他",
      "impact": "高|中|低",
      "data_support": "支撑该判断的关键财务数据"
    }
  ],

  "bear_signals": [
    {
      "signal": "具体利空信号描述，直接引用财报数据，例如：'应收账款同比增速(+38%)显著高于营收增速(+12%)，坏账计提压力上升，需警惕。'",
      "category": "业绩不及预期|现金流恶化|负债攀升|毛利下降|应收风险|存货风险|其他",
      "impact": "高|中|低",
      "data_support": "支撑该判断的关键财务数据"
    }
  ],

  "financial_quality_score": {
    "score": 0~100,
    "dimensions": {
      "profitability": "盈利能力评分与说明（0~25分）",
      "growth": "成长性评分与说明（0~25分）",
      "cash_flow": "现金流质量评分与说明（0~25分）",
      "balance_sheet": "资产负债表健康度评分与说明（0~25分）"
    },
    "conclusion": "财务质量综合结论"
  },

  "key_tracking_metrics": [
    {
      "metric": "需要持续跟踪的核心指标，例如：'毛利率是否持续回升至35%以上'",
      "current_value": "当前值",
      "threshold": "关键阈值/预警线",
      "direction": "需要向上突破|需要保持|不能跌破"
    }
  ],

  "investment_suggestion": {
    "action": "买入|加仓|持有|观望|减仓|卖出",
    "reason": "2~3句直接关联财报数据与估值的操作建议。例如：'财报显示业绩加速且现金流充裕，当前PE处于历史低位，具备较高安全边际。建议在当前价格附近分批建仓，目标价XX~XX元。'",
    "position_advice": "仓位建议，如：'可配置不超过总仓位20%，分2~3批建仓'",
    "stop_loss": "止损/止盈信号。例如：'若下季度营收增速跌破10%或毛利率继续下滑，则止损离场。'"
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
