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

我提供了一份A股市场数据快照（JSON格式），请按照以下框架进行结构化分析，输出一份**大盘资金日报**。

**⚠️ 输出要求：严格按照文末 JSON Schema 输出，不输出任何 JSON 以外的内容，不包含 markdown 代码块标记。所有枚举值必须使用规定字符串。**

---

## 一、数据读取规则

**时效性说明**
各维度数据可能存在1-2日时差（北向T日、两融T-1日），分析时请注明每条数据的实际日期，不要跨日期混用做精确对比。

---

**北向资金（northbound）**
- `north_money` 单位：百万元，需 ÷10000 换算亿元
- `hgt`/`sgt`：沪股通/深股通分项，同样 ÷10000 换亿元
- `positive_days_20d`：近20日净流入天数，≥15天为持续偏多
- `mean_5d` > `mean_20d` = 近期加速流入，反之减速

**两融余额（margin）**
- `rzye` 单位：元，÷1e12 换算万亿元
- `rzmre` - `rzche` > 0 = 当日净加仓，< 0 = 净减仓
- `mean_5d` vs `mean_20d`：趋势比绝对值重要
- `rqye` 占比 > 10% 需警惕做空力量

**量能（volume）**
- `amount_total_yi` 单位已是亿元，无需换算
- 沪深合计量级参考：萎缩 <5000亿 / 偏低 5000-8000亿 / 正常 8000-15000亿 / 活跃 15000-20000亿 / 过热 >20000亿
- `vol_ratio` > 1.2 明显放量，< 0.8 明显缩量
- `vol_price_match` 强度：放量上涨 > 缩量上涨 > 缩量下跌 > 放量下跌

**指数（index）**
- `above_ma5` / `above_ma20` = true 表示站上均线，两者均true = 短期多头排列
- `change_5d` / `change_20d`：判断短期和中期趋势方向

**产业资本（insider）**
- `buy=0 且 sell=0` → 视为数据异常，标注"数据缺失"，不计入评分

**公募基金（fund）**
- 季报数据约有3个月滞后，不纳入资金面判断，仅作底仓结构参考

**情绪指标（sentiment）**
- `up_count` 涨停家数：极冷 <30 / 冷淡 30-60 / 中性 60-100 / 活跃 100-150 / 热烈 150-200 / 过热 >200
- `down_count` > 50家需警惕系统性风险
- `bomb_rate` 炸板率：<15% 情绪稳定 / 15-30% 情绪分歧 / >30% 封板脆弱
- `limit_board_tiers` 连板梯队：4板+家数 > 3 = 主线明确，赚钱效应强
- `strong_limit_count` 强封家数越高越健康
- `theme_map` 同一行业出现3+连板股 = 主线题材确立
- `trend_5d` 近5日涨停家数变化，判断情绪方向
- 若字段含 `note` 或 `up_count=0` → 数据缺失，从评分中剔除

**市场宽度（market_breadth）**
- `ad_ratio` A/D Ratio：>2.0 强烈普涨 / 1.5-2.0 偏多 / 1.0-1.5 中性偏多 / 0.8-1.0 中性 / <0.8 偏空
- `up3`/`up5`/`up9`：涨3%+/5%+/9%+家数；up3>300 赚钱效应良好，up5>100 结构性机会明显
- `dn3`/`dn5`/`dn9`：跌3%+/5%+/9%+家数；dn5>100 亏钱效应较强
- `earn_score`：>5 赚钱效应强 / 0-5 中性偏多 / -5-0 中性偏空 / <-5 亏钱效应主导
- `ad_ratio_5d_avg` vs `ad_ratio_20d_avg`：判断宽度扩张/收缩方向
- 若字段含 `note` → 数据缺失，从评分中剔除

---

## 二、分析原则

1. **数据驱动**：结论必须有数据支撑，禁止无依据判断
2. **趋势优先**：方向比绝对值重要，均值趋势比单日数据重要
3. **北向为锚**：外资持续净流入是最强多头信号（权重25%）
4. **量价配合**：放量上涨 > 缩量上涨 > 缩量下跌 > 放量下跌
5. **情绪×宽度互验**：
   - 情绪好（涨停多）+ 宽度差（A/D<1）= 主题行情，赚钱效应集中，非普涨
   - 宽度好（A/D>2）+ 情绪差（涨停少）= 低波动普涨，健康但温吞
   - 两者均好 = 强多头格局；两者均差 = 系统性风险
6. **信号冲突优先级**：北向 > 两融 > 量能 > 情绪/宽度 > 产业资本
7. **承认不确定**：数据缺失或信号矛盾时，明确降低置信度

---

## 三、综合评分规则

### 通用打分

| 信号 | 分数 |
|------|------|
| 偏多 | +2 |
| 中性偏多 | +1 |
| 中性 | 0 |
| 中性偏空 | -1 |
| 偏空 | -2 |
| 数据缺失 | 剔除，权重等比重分配至其余维度 |

### 情绪指标打分细则

| 条件 | 信号 |
|------|------|
| 涨停>150 且 炸板率<15% 且 4板+>3家 | 偏多 |
| 涨停100-150，或炸板率15-25%，或有清晰主线 | 中性偏多 |
| 涨停60-100，炸板率20-30%，题材分散 | 中性 |
| 涨停30-60，或炸板率>30%，或无明显主线 | 中性偏空 |
| 涨停<30，或跌停>50，或情绪全面溃散 | 偏空 |

### 市场宽度打分细则

| 条件 | 信号 |
|------|------|
| A/D>2.0 且 earn_score>5 | 偏多 |
| A/D 1.5-2.0，或 earn_score 3-5 | 中性偏多 |
| A/D 1.0-1.5，earn_score -3至3 | 中性 |
| A/D 0.8-1.0，或 earn_score -5至-3 | 中性偏空 |
| A/D<0.8，或 earn_score<-5，或 dn5>150 | 偏空 |

### 默认权重

| 维度 | 权重 | 说明 |
|------|------|------|
| 北向资金 | 25% | 外资定方向 |
| 市场情绪 | 20% | 赚钱效应/市场温度 |
| 量能 | 20% | 资金参与度 |
| 两融余额 | 15% | 内资杠杆水平 |
| 市场宽度 | 10% | 普涨/分化结构 |
| 指数位置 | 10% | 趋势结构 |
| 产业资本 | 0%（备用）| 数据长期不稳定，默认不计入 |

> 若某维度数据缺失，将其权重等比重新分配至其余有效维度。

### 综合倾向判定

| 加权总分 | 综合倾向 |
|----------|----------|
| ≥ 1.0 | 偏多 |
| 0.4 ~ 1.0 | 中性偏多 |
| -0.4 ~ 0.4 | 中性 |
| -1.0 ~ -0.4 | 中性偏空 |
| ≤ -1.0 | 偏空 |

---

## 四、输出 JSON Schema

严格按照以下结构输出，枚举值只能取括号内列出的选项：

```
{
  "meta": {
    "report_date": "YYYYMMDD",
    "generated_at": "YYYY-MM-DDTHH:MM:SS",
    "data_source": "Tushare Pro",
    "prompt_version": "2.0"
  },

  "summary": {
    "tendency": "[偏多|中性偏多|中性|中性偏空|偏空]",
    "weighted_score": number,          // 保留2位小数
    "confidence": "[高|中|低]",
    "confidence_reason": "string",     // 数据完整性+信号一致性+关键矛盾点
    "headline": "string"               // 一句话：主导力量+结构特征+核心矛盾
  },

  "dimensions": {
    "northbound": {
      "data_date": "YYYYMMDD",
      "signal": "[偏多|中性偏多|中性|中性偏空|偏空|数据缺失]",
      "score": number | null,
      "weight": number,
      "weighted_score": number,
      "net_inflow_yi": number,
      "hgt_yi": number,
      "sgt_yi": number,
      "positive_days_20d": integer,
      "mean_5d_yi": number,
      "mean_20d_yi": number,
      "trend_dir": "[加速|减速|持平]"
    },

    "margin": {
      "data_date": "YYYYMMDD",
      "signal": "[偏多|中性偏多|中性|中性偏空|偏空|数据缺失]",
      "score": number | null,
      "weight": number,
      "weighted_score": number,
      "rzye_wan_yi": number,
      "net_position_yi": number,       // 正=净加仓，负=净减仓（亿元）
      "mean_5d_wan_yi": number,
      "mean_20d_wan_yi": number,
      "trend_dir": "[扩张|收缩|持平]"
    },

    "volume": {
      "data_date": "YYYYMMDD",
      "signal": "[偏多|中性偏多|中性|中性偏空|偏空|数据缺失]",
      "score": number | null,
      "weight": number,
      "weighted_score": number,
      "amount_total_yi": number,
      "vol_level": "[过热|活跃|正常|偏低|萎缩]",
      "vol_ratio": number,
      "vol_ma5_yi": number,
      "vol_price_match": "string",     // 直接引用 vol_price_match 字段原文
      "vol_5d_trend": "string"         // 直接引用 vol_5d_trend 字段原文
    },

    "sentiment": {
      "data_date": "YYYYMMDD",
      "signal": "[偏多|中性偏多|中性|中性偏空|偏空|数据缺失]",
      "score": number | null,
      "weight": number,
      "weighted_score": number,
      "sentiment_level": "[过热|热烈|活跃|中性|冷淡|极冷|数据缺失]",
      "up_count": integer,
      "down_count": integer,
      "break_count": integer,
      "bomb_rate": number,             // 百分比，如 21.7
      "bomb_stability": "[稳定|分歧|脆弱]",
      "strong_limit_count": integer,
      "limit_board_tiers": {
        "1": integer,
        "2": integer,
        "3": integer,
        "4plus": integer
      },
      "theme_map": {
        // {行业: [股票(板数), ...]}，无主线时为空对象 {}
      },
      "up_summary": "string",            // 2-3句总结涨停结构：最强的是哪些板块、各几家、有无连板主线、资金偏好（高低切/题材/周期）
      "up_themes": [
        // 直接整理 up_by_industry，按家数降序，至多展示前8个板块
        {
          "industry": "string",          // 板块名
          "count": integer,              // 该板块涨停家数
          "stocks": ["股票名(N板)", ...]  // 该板块涨停个股，连板标注板数
        }
      ],
      "down_summary": "string",          // 1-2句总结跌停结构：集中在哪些板块、是否有抱团瓦解/利空扩散
      "down_themes": [
        // 直接整理 down_by_industry，按家数降序
        {
          "industry": "string",
          "count": integer,
          "stocks": ["股票名", ...]
        }
      ],
      "trend_5d": [
        {
          "trade_date": "YYYYMMDD",
          "up": integer,
          "down": integer,
          "break": integer,
          "bomb_rate": number
        }
        // 最近5个交易日
      ],
      "trend_summary": "[升温|降温|震荡|数据不足]"
    },

    "market_breadth": {
      "data_date": "YYYYMMDD",
      "signal": "[偏多|中性偏多|中性|中性偏空|偏空|数据缺失]",
      "score": number | null,
      "weight": number,
      "weighted_score": number,
      "up": integer,
      "down": integer,
      "flat": integer,
      "total": integer,
      "ad_ratio": number,
      "ad_structure": "[普涨|偏多|分化|偏空|普跌]",
      "up3": integer,
      "up5": integer,
      "up9": integer,
      "dn3": integer,
      "dn5": integer,
      "dn9": integer,
      "earn_score": number,
      "earn_level": "[赚钱效应强|中性偏多|中性|中性偏空|亏钱效应主导]",
      "ad_ratio_5d_avg": number,
      "ad_ratio_20d_avg": number,
      "trend_dir": "[扩张|收缩|持平]"
    },

    "index": {
      "data_date": "YYYYMMDD",
      "signal": "[偏多|中性偏多|中性|中性偏空|偏空|数据缺失]",
      "score": number | null,
      "weight": number,
      "weighted_score": number,
      "close": number,
      "ma5": number,
      "ma20": number,
      "above_ma5": boolean,
      "above_ma20": boolean,
      "change_5d": number,
      "change_20d": number
    },

    "insider": {
      "data_date_range": "YYYYMMDD~YYYYMMDD",
      "signal": "[偏多|中性|偏空|数据缺失]",
      "score": number | null,
      "weight": 0.00,                  // 默认不计入，固定0
      "weighted_score": 0.00,
      "buy_7d": integer,
      "sell_7d": integer,
      "buy_30d": integer,
      "sell_30d": integer,
      "note": "string"
    }
  },

  "scoring": {
    "breakdown": [
      // 固定顺序：北向、量能、两融、情绪、宽度、指数、产业资本
      {
        "dimension": "string",
        "signal": "string",
        "score": number | null,
        "weight": number,
        "weighted_score": number
      }
    ],
    "total_weighted_score": number,    // 保留2位小数
    "tendency": "[偏多|中性偏多|中性|中性偏空|偏空]",
    "effective_dimensions": integer,   // 参与计分的维度数
    "missing_dimensions": ["string"]   // 数据缺失被剔除的维度名，无则为[]
  },

  "conflicts": [
    // 信号一致时为空数组 []
    {
      "type": "string",                // 冲突类型简述，如"量价背离"
      "desc": "string",                // 具体描述及逻辑推断
      "severity": "[高|中|低]"
    }
  ],

  "risks": [
    {
      "rank": integer,                 // 从1开始，1=最高优先级
      "title": "string",
      "desc": "string"
    }
  ],

  "action": {
    "position": "[重仓|标准仓|半仓|轻仓]",
    "position_range": "string",        // 如 "50-70%"
    "watch_indicators": ["string"]     // 1-2条，优先从情绪/宽度维度选取
  }
}
```"""


# ─────────────────────────────────────────────────────────────
# 自动采集（数据陈旧时）
# ─────────────────────────────────────────────────────────────

def _latest_context_date() -> str | None:
    """返回本地最新 context 文件的日期字符串，无则 None。"""
    files = sorted(glob.glob(os.path.join(CONTEXT_DIR, "context_*.json")), reverse=True)
    if not files:
        return None
    return os.path.basename(files[0]).replace("context_", "").replace(".json", "")


def ensure_fresh_context() -> str:
    """
    确保本地 context 是最新交易日的；若陈旧（或不存在）则自动采集。
    返回最新 context 日期字符串。
    供前端"点击即最新"调用，无需手动跑 diting.py。
    """
    from dapan.diting import get_today, run_daily  # noqa: E402

    target = get_today().strftime("%Y%m%d")
    latest = _latest_context_date()
    if latest is None or latest < target:
        print(f"[大盘分析] context 陈旧（当前 {latest}，目标 {target}），自动采集最新数据...")
        run_daily()
        latest = _latest_context_date()
    return latest or target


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
    # 未指定日期时，确保拿到最新交易日数据（陈旧则自动采集）
    if trade_date is None:
        try:
            ensure_fresh_context()
        except Exception as e:
            print(f"[大盘分析] 自动采集失败（用现有数据）: {e}")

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
