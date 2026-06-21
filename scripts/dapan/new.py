"""
国家队新闻监控模块 - news_monitor.py
数据源：Google News RSS（优先）+ Tushare news + 百度新闻
输出：命中新闻存档JSON + AI分析上下文JSON
推送：由外部模块消费 result['hits'] 实现，本模块不负责推送
依赖：pip install feedparser
"""

import json
import re
import time
import hashlib
import urllib.parse
import requests
import tushare as ts
import pandas as pd
try:
    import feedparser
    HAS_FEEDPARSER = True
except ImportError:
    HAS_FEEDPARSER = False
    print("⚠️ feedparser未安装，Google News RSS不可用。运行: pip install feedparser")
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional

# ─────────────────────────────────────────────────────────────
#  配 置 区
# ─────────────────────────────────────────────────────────────

TUSHARE_TOKEN = "474912a1549b5d7e04acd729ba06cb5880a9e3624e1eaea0f301ecee"

# 数据目录
DATA_DIR  = Path("./capital_raw_data/news")
DATA_DIR.mkdir(parents=True, exist_ok=True)

# 已推送记录（防重复）
SENT_CACHE = DATA_DIR / "sent_cache.json"

# ─────────────────────────────────────────────────────────────
#  关 键 词 配 置
# ─────────────────────────────────────────────────────────────

KEYWORD_GROUPS = {
    # 权重5（最高优先级，立即推送）
    "国家队直接动作": {
        "weight": 5,
        "keywords": [
            "中央汇金", "汇金公司", "汇金增持",
            "国家队买入", "国家队增持", "社保基金买入",
            "国家大基金", "大基金投资", "大基金领投",
            "平准基金", "证金公司",
        ]
    },
    "重大政策文件": {
        "weight": 5,
        "keywords": [
            "国务院关于", "中共中央关于", "意见稿",
            "稳定资本市场", "防范金融风险", "维护市场稳定",
            "行动方案", "实施意见", "试点方案",
        ]
    },

    # 权重4（高优先级）
    "央行/金融高层": {
        "weight": 4,
        "keywords": [
            "央行行长", "潘功胜", "利率走廊",
            "降准", "降息", "MLF", "LPR",
            "陆家嘴论坛", "金融街论坛",
            "货币政策", "流动性工具",
            "境外央行回购", "跨境资本",
        ]
    },
    "社保/主权基金": {
        "weight": 4,
        "keywords": [
            "社保基金", "社保科创基金", "全国社保基金",
            "耐心资本", "长期资本入市",
            "险资入市", "保险资金增配",
            "主权财富基金",
        ]
    },

    # 权重3（中优先级）
    "产业政策": {
        "weight": 3,
        "keywords": [
            "集成电路", "芯片国产化", "半导体补贴",
            "人工智能行动计划", "算力补贴",
            "机器人产业", "新能源补贴",
            "战略性新兴产业", "新质生产力",
        ]
    },
    "外部冲击响应": {
        "weight": 3,
        "keywords": [
            "美联储加息", "美联储降息", "美股暴跌",
            "汇率维稳", "人民币贬值", "外汇储备",
            "资本外流", "跨境资本管理",
            "中美关税", "出口管制",
        ]
    },

    # 权重2（关注）
    "市场情绪": {
        "weight": 2,
        "keywords": [
            "A股异常波动", "沪深300暴跌", "千股跌停",
            "融资盘爆仓", "北向资金大幅流出",
            "ETF大额申购", "ETF份额突增",
            "转融通暂停", "印花税下调",
        ]
    },
}

# 推送阈值：总权重≥此值才推送
PUSH_THRESHOLD = 3

# ─────────────────────────────────────────────────────────────
#  新 闻 采 集 层
# ─────────────────────────────────────────────────────────────

def fetch_tushare_news(start_dt: str, end_dt: str) -> List[Dict]:
    """
    Tushare news 接口
    字段：datetime, title, content, channels, score
    """
    try:
        ts.set_token(TUSHARE_TOKEN)
        pro = ts.pro_api()
        df = pro.news(
            src="",           # 空=全部媒体
            start_date=start_dt,
            end_date=end_dt,
            fields="datetime,title,content,channels"
        )
        if df is None or df.empty:
            return []
        records = df.to_dict("records")
        for r in records:
            r["source"] = "tushare"
        print(f"  [Tushare] 获取 {len(records)} 条新闻")
        return records
    except Exception as e:
        print(f"  [Tushare] 获取失败: {e}")
        return []


def fetch_baidu_news(keywords: List[str]) -> List[Dict]:
    """
    百度新闻搜索（RSS备用）
    """
    records = []
    headers = {
        "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                      "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    }

    # 每次只搜核心词，避免频繁请求
    search_terms = ["中央汇金", "国家大基金", "社保基金买入", "央行货币政策", "稳定资本市场"]

    for term in search_terms:
        try:
            url = f"https://news.baidu.com/ns?word={requests.utils.quote(term)}&tn=news&ie=utf-8&cl=2&ct=1"
            resp = requests.get(url, headers=headers, timeout=10)
            if resp.status_code != 200:
                continue

            # 简单解析标题
            titles = re.findall(r'<a[^>]*class="[^"]*result-title[^"]*"[^>]*>(.*?)</a>', resp.text)
            for title in titles[:5]:
                title_clean = re.sub(r'<[^>]+>', '', title).strip()
                if title_clean:
                    records.append({
                        "datetime": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        "title":    title_clean,
                        "content":  "",
                        "channels": "",
                        "source":   f"baidu_{term}"
                    })
            time.sleep(1)  # 避免频繁请求
        except Exception as e:
            print(f"  [百度] {term} 获取失败: {e}")

    print(f"  [百度] 获取 {len(records)} 条新闻")
    return records


# Google News RSS 缓存（5分钟内同关键词不重复请求）
_google_cache: Dict[str, tuple] = {}   # key -> (timestamp, results)
GOOGLE_CACHE_TTL = 300                  # 秒


def get_google_news_rss(keyword: str, language: str = "zh-CN",
                        max_results: int = 20) -> List[Dict]:
    """
    通过 Google News RSS 获取新闻（带5分钟缓存）
    :param keyword:     搜索关键词
    :param language:    语言代码，zh-CN / en-US
    :param max_results: 最大结果数
    :return:            新闻列表，字段与其他数据源统一
    """
    if not HAS_FEEDPARSER:
        return []

    # ── 缓存命中 ──
    cache_key = f"{keyword}_{language}"
    if cache_key in _google_cache:
        ts_cached, cached_results = _google_cache[cache_key]
        if time.time() - ts_cached < GOOGLE_CACHE_TTL:
            print(f"   [Google] 命中缓存: {keyword} ({len(cached_results)} 条)")
            return cached_results

    # ── 构造 RSS URL ──
    encoded_keyword = urllib.parse.quote(keyword)
    rss_url = (
        f"https://news.google.com/rss/search"
        f"?q={encoded_keyword}&hl={language}&gl=CN&ceid=CN:zh-Hans"
    )
    print(f"   [Google] 请求RSS: {rss_url[:80]}...")

    try:
        feed = feedparser.parse(rss_url)

        news_list = []
        for entry in feed.entries[:max_results]:
            # 来源
            source = ""
            if hasattr(entry, "source") and hasattr(entry.source, "title"):
                source = entry.source.title

            # 发布时间 → 统一为 "%Y-%m-%d %H:%M:%S"
            pub_dt = ""
            if hasattr(entry, "published_parsed") and entry.published_parsed:
                pub_dt = datetime(*entry.published_parsed[:6]).strftime("%Y-%m-%d %H:%M:%S")
            elif hasattr(entry, "published"):
                pub_dt = str(entry.published)

            # 摘要（去HTML标签）
            summary = ""
            if hasattr(entry, "summary"):
                summary = re.sub(r"<[^>]+>", "", entry.summary).strip()

            news_list.append({
                "datetime":       pub_dt or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "title":          entry.get("title", ""),
                "content":        summary,
                "channels":       source,
                "source":         f"google_{keyword}",
                "link":           entry.get("link", ""),
                "search_keyword": keyword,
            })

        print(f"   [Google] ✓ 获取 {len(news_list)} 条: {keyword}")

        # ── 写缓存 ──
        _google_cache[cache_key] = (time.time(), news_list)
        return news_list

    except Exception as e:
        print(f"   [Google] ❌ 获取失败 ({keyword}): {e}")
        return []


# Google News 核心搜索词（按权重分组，避免请求过多）
GOOGLE_SEARCH_TERMS = {
    "高优先级": [
        "中央汇金增持ETF",
        "国家大基金投资",
        "社保基金买入A股",
        "央行降准降息",
        "稳定资本市场政策",
    ],
    "中优先级": [
        "A股国家队",
        "证监会市场",
        "险资入市",
        "北向资金大幅",
        "稀土出口管制",
    ],
    "英文监控": [
        "China sovereign fund stocks",
        "PBOC rate cut",
        "China market stabilization",
        "Huijin ETF purchase",
    ],
}


def fetch_google_news(priority: str = "高优先级",
                      language: str = "zh-CN") -> List[Dict]:
    """
    批量拉取 Google News（按优先级选择搜索词）
    :param priority: 高优先级 / 中优先级 / 英文监控 / all
    :param language: zh-CN 或 en-US
    """
    if not HAS_FEEDPARSER:
        print("  [Google] feedparser未安装，跳过")
        return []

    if priority == "all":
        terms = [t for terms in GOOGLE_SEARCH_TERMS.values() for t in terms]
    else:
        terms = GOOGLE_SEARCH_TERMS.get(priority, [])

    all_records = []
    for term in terms:
        lang = "en-US" if priority == "英文监控" else language
        records = get_google_news_rss(term, language=lang, max_results=10)
        all_records.extend(records)
        time.sleep(0.5)   # 避免触发限速

    print(f"  [Google] 共获取 {len(all_records)} 条新闻（{priority}）")
    return all_records


# ─────────────────────────────────────────────────────────────
#  关 键 词 匹 配 层
# ─────────────────────────────────────────────────────────────

def match_keywords(title: str, content: str = "") -> Dict:
    """
    对单条新闻做关键词匹配
    返回：命中的关键词组、总权重、详细匹配
    """
    text = (title + " " + content).lower()
    hit_groups   = []
    total_weight = 0
    hit_keywords = []

    for group_name, group_cfg in KEYWORD_GROUPS.items():
        for kw in group_cfg["keywords"]:
            if kw.lower() in text:
                if group_name not in hit_groups:
                    hit_groups.append(group_name)
                    total_weight += group_cfg["weight"]
                hit_keywords.append(kw)

    return {
        "hit":          total_weight >= PUSH_THRESHOLD,
        "total_weight": total_weight,
        "hit_groups":   hit_groups,
        "hit_keywords": list(set(hit_keywords)),
    }


def analyze_news_batch(news_list: List[Dict]) -> List[Dict]:
    """批量分析新闻，返回命中列表（按权重排序）"""
    hits = []
    for item in news_list:
        title   = str(item.get("title", ""))
        content = str(item.get("content", ""))[:500]  # 只取前500字

        result = match_keywords(title, content)
        if result["hit"]:
            hits.append({
                "datetime":    item.get("datetime", ""),
                "title":       title,
                "source":      item.get("source", ""),
                "channels":    item.get("channels", ""),
                "weight":      result["total_weight"],
                "hit_groups":  result["hit_groups"],
                "hit_keywords": result["hit_keywords"],
            })

    # 按权重降序
    hits.sort(key=lambda x: x["weight"], reverse=True)
    return hits


# ─────────────────────────────────────────────────────────────
#  去 重 层
# ─────────────────────────────────────────────────────────────

def _load_cache() -> set:
    if SENT_CACHE.exists():
        with open(SENT_CACHE, "r", encoding="utf-8") as f:
            data = json.load(f)
        return set(data.get("sent", []))
    return set()


def _save_cache(cache: set):
    # 只保留最近7天的hash（防文件无限增大）
    with open(SENT_CACHE, "w", encoding="utf-8") as f:
        json.dump({"sent": list(cache)[-2000:]}, f)


def _news_hash(title: str) -> str:
    return hashlib.md5(title.encode("utf-8")).hexdigest()[:12]


def dedupe(hits: List[Dict]) -> List[Dict]:
    """过滤已推送的新闻"""
    cache = _load_cache()
    new_hits = []
    for h in hits:
        hsh = _news_hash(h["title"])
        if hsh not in cache:
            new_hits.append(h)
    return new_hits, cache


# ─────────────────────────────────────────────────────────────
#  存 档 层
# ─────────────────────────────────────────────────────────────

def save_hits(hits: List[Dict], trade_date: str):
    """保存命中新闻到本地JSON"""
    if not hits:
        return
    path = DATA_DIR / f"news_hits_{trade_date}.json"

    # 追加到当日文件
    existing = []
    if path.exists():
        with open(path, "r", encoding="utf-8") as f:
            existing = json.load(f)

    # 去重后合并
    existing_titles = {h["title"] for h in existing}
    new_items = [h for h in hits if h["title"] not in existing_titles]
    combined  = existing + new_items

    with open(path, "w", encoding="utf-8") as f:
        json.dump(combined, f, ensure_ascii=False, indent=2)

    print(f"  💾 已存档 {len(new_items)} 条新记录 -> {path.name}")


def export_news_context(trade_date: str) -> Dict:
    """
    导出新闻上下文（供AI分析使用）
    格式与大盘context一致，可合并喂给AI
    """
    path = DATA_DIR / f"news_hits_{trade_date}.json"
    if not path.exists():
        return {}

    with open(path, "r", encoding="utf-8") as f:
        hits = json.load(f)

    if not hits:
        return {}

    # 按权重分组
    high   = [h for h in hits if h["weight"] >= 5]
    medium = [h for h in hits if 3 <= h["weight"] < 5]

    context = {
        "meta": {
            "export_date": trade_date,
            "data_time":   datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "total_hits":  len(hits),
        },
        "summary": {
            "high_priority_count":   len(high),
            "medium_priority_count": len(medium),
            "top_groups": _top_groups(hits),
        },
        "high_priority":   high[:5],
        "medium_priority": medium[:10],
    }

    ctx_path = DATA_DIR / f"news_context_{trade_date}.json"
    with open(ctx_path, "w", encoding="utf-8") as f:
        json.dump(context, f, ensure_ascii=False, indent=2)

    print(f"  📋 新闻上下文已保存 -> {ctx_path.name}")
    return context


def _top_groups(hits: List[Dict]) -> List[str]:
    """统计命中最多的关键词组"""
    counter = {}
    for h in hits:
        for g in h.get("hit_groups", []):
            counter[g] = counter.get(g, 0) + 1
    return sorted(counter, key=counter.get, reverse=True)[:3]


# ─────────────────────────────────────────────────────────────
#  主 流 程
# ─────────────────────────────────────────────────────────────

def run_monitor(hours_back: int = 24) -> Dict:
    """
    主监控流程
    :param hours_back: 拉取最近N小时的新闻
    :return: 包含命中新闻和上下文的结果字典
    """
    now        = datetime.now()
    end_dt     = now.strftime("%Y-%m-%d %H:%M:%S")
    start_dt   = (now - timedelta(hours=hours_back)).strftime("%Y-%m-%d %H:%M:%S")
    trade_date = now.strftime("%Y%m%d")

    print("\n" + "="*60)
    print("  📰 国家队新闻监控")
    print("="*60)
    print(f"  监控区间: {start_dt} ~ {end_dt}")
    print(f"  命中阈值: 权重 ≥ {PUSH_THRESHOLD}")
    print("="*60 + "\n")

    # 1. 采集新闻（Google优先，Tushare/百度补充）
    print("[采集] Google News RSS（高优先级词）...")
    gg_news_hi = fetch_google_news(priority="高优先级")

    print("[采集] Google News RSS（中优先级词）...")
    gg_news_md = fetch_google_news(priority="中优先级")

    print("[采集] Google News RSS（英文监控）...")
    gg_news_en = fetch_google_news(priority="英文监控", language="en-US")

    print("[采集] Tushare 新闻...")
    ts_news = fetch_tushare_news(start_dt, end_dt)

    print("[采集] 百度新闻...")
    bd_news = fetch_baidu_news([])

    all_news = gg_news_hi + gg_news_md + gg_news_en + ts_news + bd_news
    print(f"\n[汇总] 共 {len(all_news)} 条原始新闻"
          f"（Google中文:{len(gg_news_hi)+len(gg_news_md)}"
          f" Google英文:{len(gg_news_en)}"
          f" Tushare:{len(ts_news)} 百度:{len(bd_news)}）")

    # 2. 关键词匹配
    print("[分析] 关键词匹配...")
    hits = analyze_news_batch(all_news)
    print(f"  命中 {len(hits)} 条")

    # 3. 去重
    new_hits, cache = dedupe(hits)
    print(f"  去重后 {len(new_hits)} 条新记录")

    # 4. 存档
    save_hits(new_hits, trade_date)

    # 5. 更新缓存
    for h in new_hits:
        cache.add(_news_hash(h["title"]))
    _save_cache(cache)

    # 6. 导出上下文（供推送模块或AI分析使用）
    context = export_news_context(trade_date)

    print("\n" + "="*60)
    print(f"  ✅ 监控完成！命中 {len(new_hits)} 条新记录")
    print("="*60 + "\n")

    return {
        "total_fetched": len(all_news),
        "total_hits":    len(hits),
        "new_hits":      len(new_hits),
        "hits":          new_hits,       # 供外部推送模块直接使用
        "context":       context,
    }


# ─────────────────────────────────────────────────────────────
#  命 令 行 入 口
# ─────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys

    # python news_monitor.py       -> 监控最近24小时
    # python news_monitor.py 6     -> 监控最近6小时

    hours = int(sys.argv[1]) if len(sys.argv) > 1 else 24
    result = run_monitor(hours_back=hours)

    print("💡 提示:")
    print("  每日定时运行:   python news_monitor.py 24")
    print("  结果存档位置:   capital_raw_data/news/news_hits_YYYYMMDD.json")
    print("  AI分析上下文:   capital_raw_data/news/news_context_YYYYMMDD.json")
    print("  外部推送调用:   result['hits'] 包含所有命中条目，供你的推送模块使用")
