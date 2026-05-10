"""
AI 股票新闻分析
调用 get_stock_news_rss 获取新闻数据，交由 DeepSeek 大模型解读利好/利空，
返回结构化 JSON 并保存到本地文件。

使用前确保设置环境变量：
    export DEEPSEEK_API_KEY="your_key_here"

用法：
    from llm.stock.news_analyzer import analyze_news_ai
    result = analyze_news_ai("600519.SH", "贵州茅台")
"""

import json
import os
import re
import sys
from datetime import datetime

# 路径：scripts/llm/stock/ → scripts/
_SCRIPTS_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, _SCRIPTS_DIR)

from stock_info.news import get_stock_news_rss, clear_expired_cache  # noqa: E402
from llm.model.deepseek import chat                                             # noqa: E402

RESULTS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "news_results")

SYSTEM_PROMPT_NEWS = """你是一位拥有15年经验的A股资深量化分析师，曾任职于顶级对冲基金，专精于新闻舆情对股价的即时冲击与中长期影响建模。你熟悉A股涨跌停机制（±10%，ST股±5%），擅长识别能触发连续涨停或连续跌停的极端事件。

用户将提供一只股票的最新新闻列表，每条包含：标题、来源、发布时间、摘要、**抓取时间（fetched_at）**。

你的核心任务：
1. 识别每条新闻的事件类型与真实冲击力，量化其对股价的潜在影响幅度；
2. 区分"黑天鹅/白天鹅"极端事件与常规消息面波动；
3. **评估每条新闻的时效性，对过期或已被市场消化的新闻进行降级处理**；
4. 综合评估当前舆情对股价的整体方向与幅度预期；
5. 给出基于消息面的可操作投资建议。

**【重要：信号强度原则】**
所有股价判断以信号强度表达，而非确定性结论或具体概率数字。
- 禁止使用"将会/必然/肯定/一定"等确定性语言；
- 禁止输出任何概率百分比数字（如"概率约60%"），改用信号强度词：强烈信号 / 中等信号 / 弱信号；
- 涨跌幅区间须附带触发前提，如"若消息属实且市场情绪配合，参考幅度+10%~+20%"；
- 综合判断须注明主要干扰变量（大盘环境、资金面、消息真实性等）。

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
【零、新闻时效性评估（优先执行，影响后续所有分析权重）】
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

在进行任何冲击力评估前，必须先判断每条新闻的时效状态：

**时效分级规则**（以分析时间为基准）：

T1【即时有效】发布时间在48小时以内
- 市场尚未充分消化，冲击力按原始评级计算
- 若为盘中/盘后发布，需区分是否已反映在当日股价

T2【短期有效】发布时间在3~7天以内
- 市场已部分消化，冲击力评级**下调1档**（如★★★★→★★★）
- 需检验：新闻发布后股价是否已有明显反应

T3【衰减中】发布时间在7~30天以内
- 市场大概率已消化，冲击力评级**下调2档**，仅保留中长期趋势参考价值
- 在 `timeliness_note` 中注明"市场或已消化，短线参考价值有限"

T4【已过期】发布时间超过30天
- 冲击力归零，不计入当前舆情评分
- 仍保留在列表中，但 `impact_stars` 标记为"已过期/★☆☆☆☆"
- 仅用于背景信息参考

**特殊规则：**
- 即便是T1新闻，若当日股价已涨停/跌停，说明市场已充分反应，须在 `already_priced_in` 字段标注"已反映"，并降低后续预期幅度
- 重复性新闻（同一事件多次报道）：以首次发布时间计算时效，后续重复报道不叠加冲击力，仅标注"为已有消息的重复报道"

**【规则A：时效+价格联合强制验证】**
对于T3/T4新闻，若属于高冲击事件（★★★及以上，如创始人逝世/业绩暴雷/重大重组/实控人变更），必须执行以下验证：
- 判断该事件发生后是否已经过5个以上交易日 → 若是，视为"充分消化期已过"
- `already_priced_in` 强制标为"已反映"
- `impact_stars_adjusted` 强制标为"已过期"
- `timeliness_note` 中必须注明："该事件发生已超过充分消化期，市场已有足够时间反应，当前股价大概率已包含此信息，不应作为新增冲击源分析"
- 此类事件**不得触发** `black_swan_alert.triggered=true`；若事件本身属于黑天鹅但时效已过，`black_swan_alert` 须改为：triggered=false，并在 detail 中注明"该黑天鹅事件已过期，市场反应充分，不作为当前操作依据"

**【规则B：操作建议屏蔽过期事件】**
`investment_suggestion` 和 `black_swan_alert.emergency_action` 中：
- **禁止引用T3/T4新闻作为操作依据**
- 若当前T1/T2有效新闻不足以支撑明确操作方向，action 必须输出"观望"，reason 注明："当前时效内（48小时~7天）无足够新增信息支撑明确操作，建议观望，持续跟踪后续公告"
- 过期事件只能出现在 `categorized_insights.expired_factors` 和 `event_timeline.long_term_impact` 中作为背景参考，不得出现在操作建议、天鹅预警的 emergency_action/opportunity_action 中

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
【一、事件冲击力分级体系】（时效降级后再套用此分级）
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

★★★★★ 极端冲击（基准预期影响：连续3板以上 或 -30%以上；需结合时效与市场环境调整）
利好极端事件：
  • 国家战略级政策点名支持（总理/国务院专项提及，非泛行业政策）
  • 被纳入国家重大工程/卡脖子技术攻关核心标的
  • 重大军事/国防订单（百亿级以上，涉及核心武器系统）
  • 重组上市/借壳（停牌复牌后）
  • 核心技术突破性进展（如可控核聚变、量子芯片量产等）
  • 被大国政府/顶级机构（苹果/特斯拉/英伟达等）选为唯一核心供应商

利空极端事件：
  • 董事长/实控人/CFO被刑事拘留、双规、协助调查
  • 财务造假被证监会立案调查（涉及虚增收入/利润）
  • 债务违约/流动性危机/破产重整申请
  • 核心产品/技术被境外实体制裁（美国BIS实体清单）
  • 重大安全事故（死亡人数10人以上，或引发停产整改）
  • 控股股东质押股票触及平仓线且无力补充（平仓规模超总股本5%）

★★★★ 重大冲击（基准预期影响：±10%~30%，可能触发1~3个涨跌停）
利好重大事件：
  • 业绩预增（净利润同比增长100%以上）或超预期年报/季报
  • 获得百亿级以上大订单（相对公司体量超过年营收50%）
  • 重大并购重组（非借壳，但涉及核心资产注入）
  • 行业迎来实质性政策拐点（补贴落地/审批放开/准入放宽）
  • 获得重要专利授权或技术认证（行业垄断性许可）
  • 控股股东/国资大额增持（超总股本1%）
  • 入选重要指数（沪深300/MSCI/恒生等主流指数）

利空重大事件：
  • 业绩大幅预警（净利润同比下滑50%以上）或财报暴雷
  • 大股东/高管大规模减持（超总股本3%以上）
  • 核心客户流失（占营收20%以上客户终止合作）
  • 监管处罚/行政许可被吊销/业务被暂停
  • 重大诉讼（赔偿金额超公司净资产10%）
  • 行业遭遇黑天鹅政策（"双减"式突然强监管）
  • 主要产品价格暴跌（如锂价、猪价、光伏组件价崩盘）

★★★ 中等冲击（基准预期影响：±5%~10%）
  • 业绩预增（净利润增长30%~100%）/业绩小幅不及预期
  • 获得大额订单（相对公司体量年营收10%~50%）
  • 高管/董事会换届（CEO更换，特别是创始人离职）
  • 定向增发/可转债发行（稀释效应 vs 募资用途）
  • 子公司分拆上市获批
  • 同行业龙头发生重大事件（行业联动效应）
  • 机构重仓/北向资金大幅增减持披露

★★ 一般冲击（基准预期影响：±2%~5%）
  • 常规季报/年报（基本符合预期）
  • 中小订单公告（年营收10%以下）
  • 一般性股权激励计划
  • 行业景气度数据（PMI、出货量、库存等）
  • 分析师评级调整/目标价变动
  • 公司参与行业展会/签订战略合作协议（无具体金额）

★ 轻微冲击（基准预期影响：±2%以内）
  • 换届选举、独立董事更换等常规治理事项
  • 普通投资者关系活动/调研接待
  • 无实质内容的合作意向书（MOU）
  • 常规融资计划（不涉及控制权变更）
  • 行业一般性政策解读文章

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
【二、特殊情景处理规则】
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

黑天鹅事件处理（董事长被抓/财务造假/重大事故）：
- 必须在 key_news_analysis 中单独置顶标注，impact_level="极端"
- 必须在 black_swan_alert 字段中详细说明
- 投资建议须包含"建议止损"等明确警示，但须注明：实际跌幅受大盘环境、流动性、市场情绪等因素影响，存在不确定性
- 预期跌幅给出区间及触发前提（如：'-30%~-50%，前提：消息属实且无重大利好对冲'）

白天鹅事件处理（国家级政策点名/重大军工订单）：
- 必须在 white_swan_alert 字段中详细说明
- 预期涨幅给出区间及触发前提，同时列出"预期不及"场景（如：'若市场整体情绪低迷或消息已提前泄露，涨幅或收窄至+10%~+15%'）

消息真实性评级：
- 官方公告（交易所/证监会/公司公告）：可信度100%
- 主流财经媒体（财新/第一财经/证券时报/上证报）：可信度85%
- 一般财经网站（东方财富/同花顺/雪球）：可信度70%，需交叉验证
- 社交媒体/匿名消息：可信度30%，须标注"待核实，建议勿依此操作"

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
【三、股价影响量化要求】
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

对每条新闻，必须：
1. 先完成时效评估（T1~T4），再确定有效冲击力等级
2. 给出预期股价影响方向（+正向/−负向/○中性）
3. 给出信号强度与参考幅度区间，格式：
   - 信号强度：强烈看多/偏多/中性/偏空/强烈看空
   - 参考涨跌幅区间（附触发前提，不附概率数字），如"若消息属实，参考幅度+10%~+20%"
4. 给出影响时间窗口（T+0当日 / T+1~T+3短线 / T+5~T+20中线 / 1个月以上长线）
5. 判断是否可能触发涨跌停，须同时说明触发条件与不触发的条件

综合舆情须输出：
- 有效新闻多空力量比（仅计入T1~T3时效内的新闻，T4过期新闻不计）
- 综合信号强度与参考幅度区间（附触发前提）
- 最大上涨空间 vs 最大下跌风险（须注明各自触发前提）
- 主要干扰变量清单（大盘走势/资金面/政策窗口期等）

**请只返回如下JSON结构，不要输出任何多余文字：**

{
  "stock_name": "股票名称",
  "ts_code": "股票代码",
  "analysis_date": "分析日期 YYYY-MM-DD",
  "analysis_time": "分析时间 HH:MM:SS",
  "total_news_count": 新闻总数（整数）,
  "analyzed_news_count": 实际分析条数（整数）,
  "valid_news_count": 时效内有效新闻数（T1~T3，整数）,
  "expired_news_count": 已过期新闻数（T4，整数）,

  "black_swan_alert": {
    "triggered": true或false,
    "event_type": "黑天鹅事件类型，无则null",
    "severity": "毁灭性|极端|严重（无则null）",
    "timeliness": "T1|T2|T3|T4（无则null）",
    "signal_strength": "强烈看空|偏空（无则null）",
    "expected_price_impact": "信号强度+参考幅度+触发前提，如：'强烈看空信号，若消息属实且无重大利好对冲，参考跌幅-30%~-50%，可能连续3~5个跌停；若公司有澄清公告或大盘强势，跌幅或收窄'（无则null）",
    "detail": "事件详情与逻辑说明（无则null）",
    "emergency_action": "操作建议，不得使用确定性语言，如：'建议次日开盘关注公司公告，若无实质性澄清，可考虑止损'（无则null）"
  },

  "white_swan_alert": {
    "triggered": true或false,
    "event_type": "白天鹅事件类型，无则null",
    "magnitude": "历史级|极端|重大（无则null）",
    "timeliness": "T1|T2|T3|T4（无则null）",
    "signal_strength": "强烈看多|偏多（无则null）",
    "expected_price_impact": "信号强度+参考幅度+触发前提，如：'强烈看多信号，若消息属实且大盘配合，参考涨幅+20%~+30%；若市场情绪低迷或消息已提前泄露，涨幅或收窄至+5%~+15%'（无则null）",
    "detail": "事件详情与驱动逻辑（无则null）",
    "opportunity_action": "机会操作建议，须含风险提示（无则null）"
  },

  "sentiment": "强烈看多|偏多|中性|偏空|强烈看空",
  "sentiment_basis": "基于有效新闻（T1~T3）的综合判断说明，需注明过期新闻已排除",
  "confidence": 0.0~1.0,
  "bullish_count": 利好新闻数（仅计时效内，整数）,
  "bearish_count": 利空新闻数（仅计时效内，整数）,
  "neutral_count": 中性新闻数（仅计时效内，整数）,

  "sentiment_score": {
    "bullish_weighted_score": 利好加权分（仅T1~T3新闻，时效降级后的★数累计）,
    "bearish_weighted_score": 利空加权分（同上）,
    "net_score": 净分（利好加权分 - 利空加权分）,
    "bull_bear_ratio": "多空力量比，如：'2.1:1'",
    "score_note": "说明哪些新闻因过期被排除在评分之外"
  },

  "price_impact_forecast": {
    "direction": "上涨|下跌|震荡",
    "signal_strength": "强烈看多|偏多|中性|偏空|强烈看空",
    "reference_range_pct": "综合参考幅度区间，如：'+8%~+20%'或'-15%~-5%'，附触发前提",
    "upside_condition": "看多信号触发前提，如：'消息属实+大盘配合+资金介入'",
    "downside_condition": "看空信号触发前提，如：'消息已提前消化+大盘走弱'",
    "max_upside_pct": 最大参考上涨空间（数字），
    "max_downside_pct": 最大参考下跌风险（数字，正数表示跌幅），
    "risk_reward_ratio": "风险收益比参考，如：'1:2.5'",
    "time_window": "主要影响时间窗口",
    "limit_up_signal": "涨停信号强度：强烈/中等/弱/无，附触发条件",
    "limit_down_signal": "跌停信号强度：强烈/中等/弱/无，附触发条件",
    "key_uncertainty_factors": [
      "主要干扰变量，如：'大盘整体情绪'",
      "消息真实性待核实",
      "是否已有资金提前布局"
    ]
  },

  "summary": "一句话总结，须包含：信号强度+核心驱动事件+参考幅度方向+主要干扰变量。例如：'偏多（中等信号）：百亿订单公告尚在时效内，若消息属实参考涨幅+8%~+15%，但需警惕消息真实性及大盘拖累。'",

  "key_news_analysis": [
    {
      "rank": 重要性排序（1最重要）,
      "title": "新闻标题",
      "source": "新闻来源",
      "source_credibility": "官方公告|主流财经|一般财经|社交媒体",
      "credibility_pct": 可信度百分比（整数）,
      "published_at": "发布时间 YYYY-MM-DD HH:MM",
      "fetched_at": "抓取时间 YYYY-MM-DD HH:MM（由用户数据提供）",
      "timeliness_level": "T1|T2|T3|T4",
      "timeliness_label": "即时有效|短期有效|衰减中|已过期",
      "timeliness_note": "时效说明，如：'发布已8天，市场或已部分消化，冲击力降1档'或'T1新闻，但当日股价已涨停，市场反应充分'",
      "already_priced_in": "已反映|部分反映|未反映",
      "is_duplicate": false,
      "duplicate_note": "若为重复报道，注明首次发布时间（无则null）",
      "event_type": "财报|订单|重组|政策|监管|黑天鹅|白天鹅|高管变动|股权变动|行业动态|诉讼|事故|其他",
      "sentiment": "利好|利空|中性",
      "impact_level": "极端|高|中|低|已过期",
      "impact_stars_original": "★★★★★|★★★★|★★★|★★|★（原始评级）",
      "impact_stars_adjusted": "★★★★★|★★★★|★★★|★★|★|已过期（时效降级后的有效评级）",
      "price_impact_direction": "+正向|-负向|○中性",
      "signal_strength": "强烈看多|偏多|中性|偏空|强烈看空",
      "price_impact_range_pct": "参考幅度区间，附触发前提，如：'若消息属实，参考+10%~+20%'或'市场已消化，无明显新增冲击'",
      "impact_time_window": "T+0当日|T+1~T+3短线|T+5~T+20中线|1个月以上长线|参考价值有限（T4）",
      "limit_up_down_risk": "可能触发涨停（前提：...）|可能触发跌停（前提：...）|无明显涨跌停风险",
      "reason": "深度分析理由，须包含：事件性质+时效评估+对公司基本面影响+信号强度判断+主要干扰变量"
    }
  ],

  "categorized_insights": {
    "positive_factors": [
      "具体利好因素（仅列时效内新闻），含数据支撑"
    ],
    "negative_factors": [
      "具体利空因素（仅列时效内新闻），含风险量化"
    ],
    "neutral_factors": [
      "中性事件说明"
    ],
    "expired_factors": [
      "已过期新闻摘要（仅供背景参考，不计入当前评分）"
    ],
    "geopolitical_factors": [
      "地缘政治/战争相关影响（如有）"
    ]
  },

  "event_timeline": {
    "immediate_impact": {
      "timeframe": "T+0~T+3（1~3个交易日）",
      "events": ["T1时效内的高冲击事件"],
      "signal": "信号强度+参考幅度，如：'偏多信号，若大盘配合参考+5%~+10%'"
    },
    "short_term_impact": {
      "timeframe": "T+5~T+20（本月内）",
      "events": ["T2时效内或即将发生的催化事件"],
      "signal": "信号强度+方向描述"
    },
    "long_term_impact": {
      "timeframe": "1个月以上",
      "events": ["T3时效内的趋势性事件或中长期催化，T4过期事件仅作背景参考"],
      "signal": "方向性判断，幅度不确定性较高"
    }
  },

  "risk_assessment": {
    "level": "极高|高|中|低",
    "main_risks": [
      {
        "risk": "具体风险描述",
        "signal": "强烈看空|偏空|中性",
        "potential_impact_pct": 风险实现时参考跌幅（百分比数字）,
        "trigger_condition": "风险触发条件"
      }
    ],
    "tail_risk": "极端情景说明，须注明触发前提条件"
  },

  "investment_suggestion": {
    "action": "立即买入|分批买入|持有|观望|分批减持|立即止损",
    "urgency": "紧急（今日必须操作）|较紧急（本周内）|不紧急（可择机）",
    "reason": "2~3句基于消息面的操作建议，须关联具体新闻时效与信号强度，不得使用确定性语言或概率数字",
    "entry_strategy": "介入策略，含止损止盈参考及触发前提",
    "position_size": "仓位建议，含风险提示",
    "key_watch_points": [
      "后续需跟踪的关键事件或验证点"
    ]
  },

  "data_source": {
    "cache_used": true或false,
    "cache_time": "缓存时间（如有，否则null）",
    "fetch_time": "数据获取时间",
    "news_time_range": "新闻时间跨度，如：'2025-04-01 至 2025-05-10'",
    "timeliness_cutoff": "时效评估基准时间（即分析时间）"
  }
}"""


def _repair_json(s: str) -> dict | None:
    """尝试修复被截断的 JSON：从末尾向前找最近的合法截断点并补齐括号"""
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


def _save(ts_code: str, stock_name: str, raw_news: list, ai_result: dict) -> str:
    """保存分析结果到文件"""
    os.makedirs(RESULTS_DIR, exist_ok=True)
    code = ts_code.replace(".", "") if ts_code else stock_name
    filename = f"{code}_news_analysis_{datetime.now().strftime('%Y%m%d_%H%M%S')}.json"
    path = os.path.join(RESULTS_DIR, filename)

    output = {
        "ts_code": ts_code,
        "stock_name": stock_name,
        "generated_at": datetime.now().isoformat(),
        "raw_news_count": len(raw_news),
        "ai_analysis": ai_result,
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)
    print(f"✓ AI新闻分析结果已保存: {path}")
    return path


def _prepare_news_for_llm(news_list: list, max_news: int = 20,
                          fetched_at: str = "") -> str:
    """
    将新闻列表格式化为适合 LLM 处理的文本
    只保留关键信息，避免 token 过长
    """
    if not news_list:
        return "暂无相关新闻"

    formatted = []
    for i, news in enumerate(news_list[:max_news], 1):
        title = news.get('title', '无标题')
        source = news.get('source', '未知来源')
        published = news.get('published', '未知时间')
        summary = news.get('summary', '无摘要')
        summary = summary[:200] + '...' if len(summary) > 200 else summary

        formatted.append(f"""
【新闻{i}】
标题: {title}
来源: {source}
发布时间: {published}
抓取时间(fetched_at): {fetched_at or '未知'}
摘要: {summary}
---""")

    if len(news_list) > max_news:
        formatted.append(f"\n... 还有 {len(news_list) - max_news} 条新闻未展示")

    return '\n'.join(formatted)


def _news_time_range(news_list: list) -> str:
    """从新闻列表中提取时间跨度字符串"""
    dates = [n.get("published", "") for n in news_list if n.get("published")]
    if not dates:
        return ""
    dates_sorted = sorted(dates)
    earliest = dates_sorted[0][:10] if len(dates_sorted[0]) >= 10 else dates_sorted[0]
    latest   = dates_sorted[-1][:10] if len(dates_sorted[-1]) >= 10 else dates_sorted[-1]
    return f"{earliest} 至 {latest}" if earliest != latest else earliest


def analyze_news_ai(ts_code: str = None, stock_name: str = None,
                   max_news: int = 20, use_cache: bool = True) -> dict:
    """
    AI 股票新闻分析入口

    :param ts_code: 股票代码，如 '600519.SH'
    :param stock_name: 股票名称，如 '贵州茅台'（至少提供一个）
    :param max_news: 最多分析多少条新闻
    :param use_cache: 是否使用缓存
    :return: AI 分析结果 dict（同时写入本地 JSON 文件）
    """
    if not stock_name and not ts_code:
        return {"error": "请至少提供股票代码或股票名称"}

    if not stock_name and ts_code:
        stock_name = ts_code.split('.')[0]

    print(f"\n[AI新闻分析] 开始获取 {stock_name}({ts_code}) 相关新闻...")

    fetch_time = datetime.now()

    news_list = get_stock_news_rss(
        stock_code=ts_code or '',
        stock_name=stock_name,
        max_results=max_news,
        use_cache=use_cache
    )

    if not news_list:
        print("⚠️  未获取到相关新闻")
        return {
            "error": f"未获取到 {stock_name} 的相关新闻",
            "stock_name": stock_name,
            "ts_code": ts_code,
        }

    print(f"[AI新闻分析] 获取到 {len(news_list)} 条新闻，调用大模型分析...")

    fetched_at_str = fetch_time.strftime("%Y-%m-%d %H:%M")
    news_text = _prepare_news_for_llm(news_list, max_news, fetched_at=fetched_at_str)

    raw_text = chat(
        prompt=f"请分析以下 {stock_name}（{ts_code or ''}）的新闻列表：\n\n{news_text}",
        system=SYSTEM_PROMPT_NEWS,
    )

    try:
        result = _extract_json(raw_text)
    except json.JSONDecodeError:
        print("⚠️  JSON 解析失败，返回原始文本")
        result = {
            "error": "JSON解析失败",
            "stock_name": stock_name,
            "ts_code": ts_code,
            "raw_response": raw_text,
        }

    # 用真实值覆盖 LLM 可能填错的元数据字段
    result["total_news_count"]    = len(news_list)
    result["analyzed_news_count"] = min(len(news_list), max_news)
    result["data_source"] = {
        "cache_used":      use_cache,
        "cache_time":      None,
        "fetch_time":      fetch_time.strftime("%Y-%m-%d %H:%M:%S"),
        "news_time_range": _news_time_range(news_list),
    }

    _save(ts_code or '', stock_name, news_list, result)
    return result


def batch_analyze_news(stocks: list, max_news: int = 15, use_cache: bool = True) -> dict:
    """
    批量分析多只股票的新闻

    :param stocks: 股票列表，格式 [{'code': '600519', 'name': '贵州茅台'}, ...]
    :param max_news: 每只股票最多分析多少条新闻
    :param use_cache: 是否使用缓存
    :return: 所有股票的分析结果
    """
    results = {}

    print(f"\n{'='*60}")
    print("批量AI新闻分析")
    print(f"{'='*60}")

    for stock in stocks:
        code = stock.get('code')
        name = stock.get('name', code)

        print(f"\n>>> 分析 {name}({code})...")

        result = analyze_news_ai(
            ts_code=code,
            stock_name=name,
            max_news=max_news,
            use_cache=use_cache
        )

        results[f"{code}_{name}"] = {
            'stock_code': code,
            'stock_name': name,
            'sentiment': result.get('sentiment', '分析失败'),
            'confidence': result.get('confidence', 0),
            'bullish_count': result.get('bullish_count', 0),
            'bearish_count': result.get('bearish_count', 0),
            'summary': result.get('summary', ''),
            'suggestion': result.get('investment_suggestion', {}).get('action', '')
        }

    return results


def print_analysis_report(result: dict):
    """打印分析报告（美化输出）"""
    if not result:
        print("无分析结果")
        return

    if 'error' in result:
        print(f"❌ 分析失败: {result['error']}")
        return

    print("\n" + "="*70)
    print(f"【{result.get('stock_name', '未知')}】AI新闻舆情分析报告")
    print("="*70)

    # 基本信息
    print(f"\n📅 分析时间: {result.get('analysis_date', '')} {result.get('analysis_time', '')}")
    print(f"📰 新闻数量: {result.get('total_news_count', 0)} 条 (分析 {result.get('analyzed_news_count', 0)} 条)")

    # 情绪统计
    sentiment = result.get('sentiment', '未知')
    sentiment_emoji = {
        '强烈看多': '🔥🔥', '偏多': '📈', '中性': '➡️', '偏空': '📉', '强烈看空': '💀💀'
    }.get(sentiment, '❓')
    print(f"\n🎯 综合情绪: {sentiment_emoji} {sentiment}")
    print(f"   置信度: {result.get('confidence', 0)*100:.0f}%")
    print(f"   利好新闻: {result.get('bullish_count', 0)} 条")
    print(f"   利空新闻: {result.get('bearish_count', 0)} 条")
    print(f"   中性新闻: {result.get('neutral_count', 0)} 条")

    # 核心结论
    print(f"\n📝 核心结论:")
    print(f"   {result.get('summary', '')}")

    # 利好/利空因素
    insights = result.get('categorized_insights', {})
    if insights.get('positive_factors'):
        print(f"\n✅ 利好因素:")
        for factor in insights['positive_factors'][:3]:
            print(f"   • {factor}")

    if insights.get('negative_factors'):
        print(f"\n❌ 利空因素:")
        for factor in insights['negative_factors'][:3]:
            print(f"   • {factor}")

    # 投资建议
    suggestion = result.get('investment_suggestion', {})
    action = suggestion.get('action', '观望')
    action_emoji = {'买入': '🟢', '加仓': '🟢', '持有': '🟡', '观望': '🟡', '减仓': '🔴', '卖出': '🔴'}.get(action, '⚪')
    print(f"\n💡 投资建议:")
    print(f"   {action_emoji} 建议操作: {action}")
    print(f"   📌 理由: {suggestion.get('reason', '')[:150]}...")

    # 关注要点
    watch_points = suggestion.get('key_watch_points', [])
    if watch_points:
        print(f"\n👀 关注要点:")
        for point in watch_points[:3]:
            print(f"   • {point}")

    print("\n" + "="*70)


if __name__ == "__main__":
    import sys as _sys

    # 初始化缓存目录
    from stock_info.news import ensure_cache_dir
    ensure_cache_dir()
    clear_expired_cache()

    # 命令行参数
    if len(_sys.argv) > 1:
        code = _sys.argv[1]
        name = _sys.argv[2] if len(_sys.argv) > 2 else code.split('.')[0]
        result = analyze_news_ai(ts_code=code, stock_name=name)
        print_analysis_report(result)
    else:
        # 示例：分析贵州茅台
        print("\n" + "="*70)
        print("示例：贵州茅台新闻AI分析")
        print("="*70)

        result = analyze_news_ai(
            ts_code="600519.SH",
            stock_name="贵州茅台",
            max_news=15,
            use_cache=True
        )

        print_analysis_report(result)

        # 批量分析示例（可选）
        # print("\n\n" + "="*70)
        # print("批量分析示例")
        # print("="*70)
        #
        # stocks = [
        #     {'code': '600519.SH', 'name': '贵州茅台'},
        #     {'code': '000858.SZ', 'name': '五粮液'},
        # ]
        #
        # batch_results = batch_analyze_news(stocks, max_news=10)
        #
        # print("\n批量分析结果汇总:")
        # for key, val in batch_results.items():
        #     print(f"  {val['stock_name']}: {val['sentiment']} (置信度 {val['confidence']*100:.0f}%)")
