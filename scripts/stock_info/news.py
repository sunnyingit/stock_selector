import feedparser
import requests
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import json
import time
import os
import hashlib
from functools import wraps

# 缓存配置
CACHE_DIR = "stock_cache_news_rss"
CACHE_TTL_SECONDS = 300  # 5分钟 = 300秒

def ensure_cache_dir():
    """确保缓存目录存在"""
    if not os.path.exists(CACHE_DIR):
        os.makedirs(CACHE_DIR)
        print(f"✓ 创建缓存目录: {CACHE_DIR}")

def get_cache_key(keyword, language='zh-CN'):
    """生成缓存键"""
    cache_str = f"{keyword}_{language}"
    return hashlib.md5(cache_str.encode()).hexdigest()

def get_cache_file_path(cache_key):
    """获取缓存文件路径"""
    return os.path.join(CACHE_DIR, f"{cache_key}.json")

def is_cache_valid(file_path):
    """检查缓存是否有效（5分钟内）"""
    if not os.path.exists(file_path):
        return False

    file_mtime = os.path.getmtime(file_path)
    current_time = time.time()

    if current_time - file_mtime <= CACHE_TTL_SECONDS:
        return True
    return False

def load_from_cache(file_path):
    """从缓存加载数据"""
    try:
        with open(file_path, 'r', encoding='utf-8') as f:
            data = json.load(f)

        # 检查缓存是否过期
        cache_time = data.get('cache_time', 0)
        if time.time() - cache_time <= CACHE_TTL_SECONDS:
            print(f"   ✓ 从缓存加载 (缓存时间: {datetime.fromtimestamp(cache_time).strftime('%H:%M:%S')})")
            return data.get('news_list', [])
        else:
            print(f"   ⚠️ 缓存已过期")
            return None
    except Exception as e:
        print(f"   ⚠️ 缓存读取失败: {e}")
        return None

def save_to_cache(file_path, news_list):
    """保存数据到缓存"""
    try:
        cache_data = {
            'cache_time': time.time(),
            'cache_expires': time.time() + CACHE_TTL_SECONDS,
            'news_list': news_list,
            'total_count': len(news_list)
        }
        with open(file_path, 'w', encoding='utf-8') as f:
            json.dump(cache_data, f, ensure_ascii=False, indent=2)
        print(f"   ✓ 已缓存 {len(news_list)} 条新闻 (有效期5分钟)")
        return True
    except Exception as e:
        print(f"   ⚠️ 缓存保存失败: {e}")
        return False

def cached_news_fetcher(ttl_seconds=300):
    """
    缓存装饰器，用于新闻获取函数
    :param ttl_seconds: 缓存有效期（秒）
    """
    def decorator(func):
        @wraps(func)
        def wrapper(keyword, language='zh-CN', *args, **kwargs):
            ensure_cache_dir()
            cache_key = get_cache_key(keyword, language)
            cache_file = get_cache_file_path(cache_key)

            # 尝试从缓存加载
            if is_cache_valid(cache_file):
                cached_data = load_from_cache(cache_file)
                if cached_data is not None:
                    return cached_data

            # 缓存无效或不存在，调用原函数获取数据
            print(f"   🔄 缓存无效或不存在，正在获取最新数据...")
            news_list = func(keyword, language, *args, **kwargs)

            # 保存到缓存
            if news_list:
                save_to_cache(cache_file, news_list)

            return news_list
        return wrapper
    return decorator

@cached_news_fetcher(ttl_seconds=300)
def get_google_news_rss(keyword, language='zh-CN', max_results=20):
    """
    通过Google News RSS获取新闻（带5分钟缓存）
    :param keyword: 搜索关键词
    :param language: 语言代码 (zh-CN, en-US)
    :param max_results: 最大结果数
    :return: 新闻列表
    """
    import urllib.parse

    # RFC 3986 编码关键词
    encoded_keyword = urllib.parse.quote(keyword)

    # Google News RSS URL
    rss_url = f"https://news.google.com/rss/search?q={encoded_keyword}&hl={language}&gl=CN"

    print(f"   请求RSS: {rss_url[:80]}...")

    try:
        # 解析RSS feed
        feed = feedparser.parse(rss_url)

        news_list = []

        for entry in feed.entries[:max_results]:
            # 提取来源信息
            source = ''
            if hasattr(entry, 'source'):
                source = entry.source.title if hasattr(entry.source, 'title') else ''

            # 提取发布时间
            pub_date = ''
            if hasattr(entry, 'published'):
                pub_date = entry.published

            # 提取摘要
            summary = ''
            if hasattr(entry, 'summary'):
                summary = entry.summary

            news_list.append({
                'title': entry.title,
                'link': entry.link,
                'source': source,
                'published': pub_date,
                'summary': summary,
                'search_keyword': keyword
            })

        print(f"   ✓ 从API获取到 {len(news_list)} 条新闻")
        return news_list

    except Exception as e:
        print(f"   ❌ 获取RSS失败: {e}")
        return []

def get_stock_news_rss(stock_code, stock_name=None, max_results=20, use_cache=True):
    """
    通过RSS获取股票相关新闻（带缓存）
    :param stock_code: 股票代码
    :param stock_name: 股票名称
    :param max_results: 最大结果数
    :param use_cache: 是否使用缓存
    :return: 新闻列表
    """
    all_news = []

    if not use_cache:
        # 不使用缓存时，临时禁用缓存装饰器
        global get_google_news_rss
        original_func = get_google_news_rss
        get_google_news_rss = get_google_news_rss.__wrapped__

    try:
        # 使用股票名称搜索
        if stock_name:
            print(f"\n📰 搜索关键词: {stock_name}")
            news = get_google_news_rss(stock_name, max_results=max_results)
            all_news.extend(news)

        # 使用股票代码搜索
        if stock_code and stock_code != stock_name:
            print(f"\n📰 搜索关键词: {stock_code}")
            news = get_google_news_rss(stock_code, max_results=max_results//2)
            all_news.extend(news)
    finally:
        if not use_cache:
            get_google_news_rss = original_func

    # 去重
    seen_titles = set()
    unique_news = []
    for news in all_news:
        if news['title'] not in seen_titles:
            seen_titles.add(news['title'])
            unique_news.append(news)

    # 按发布时间降序排列（最新在前）
    def _pub_ts(item):
        pub = item.get('published', '')
        if not pub:
            return datetime.min.replace(tzinfo=timezone.utc)
        try:
            return parsedate_to_datetime(pub)
        except Exception:
            return datetime.min.replace(tzinfo=timezone.utc)

    unique_news.sort(key=_pub_ts, reverse=True)

    return unique_news

def get_cached_news_with_fallback(keyword, max_retries=2):
    """
    带重试机制的缓存新闻获取
    :param keyword: 搜索关键词
    :param max_retries: 最大重试次数
    :return: 新闻列表
    """
    for attempt in range(max_retries):
        try:
            news = get_google_news_rss(keyword, max_results=15)
            if news:
                return news
            if attempt < max_retries - 1:
                print(f"   第 {attempt + 1} 次尝试失败，2秒后重试...")
                time.sleep(2)
        except Exception as e:
            print(f"   第 {attempt + 1} 次尝试失败: {e}")
            if attempt < max_retries - 1:
                time.sleep(2)

    return []

def clear_expired_cache():
    """清理过期的缓存文件"""
    ensure_cache_dir()
    current_time = time.time()
    deleted_count = 0

    for filename in os.listdir(CACHE_DIR):
        if filename.endswith('.json'):
            filepath = os.path.join(CACHE_DIR, filename)
            file_mtime = os.path.getmtime(filepath)

            if current_time - file_mtime > CACHE_TTL_SECONDS:
                os.remove(filepath)
                deleted_count += 1

    if deleted_count > 0:
        print(f"✓ 清理了 {deleted_count} 个过期缓存文件")
    else:
        print("✓ 没有过期的缓存文件")

def get_cache_info():
    """获取缓存信息"""
    ensure_cache_dir()

    print(f"\n{'='*60}")
    print("缓存信息")
    print(f"{'='*60}")
    print(f"缓存目录: {CACHE_DIR}")
    print(f"缓存有效期: {CACHE_TTL_SECONDS}秒 (5分钟)")
    print(f"当前时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"\n缓存文件列表:")
    print("-" * 60)

    total_size = 0
    cache_files = []

    for filename in os.listdir(CACHE_DIR):
        if filename.endswith('.json'):
            filepath = os.path.join(CACHE_DIR, filename)
            file_mtime = os.path.getmtime(filepath)
            file_size = os.path.getsize(filepath) / 1024
            total_size += file_size

            age_seconds = time.time() - file_mtime
            age_minutes = age_seconds / 60

            # 读取缓存元数据
            try:
                with open(filepath, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                    news_count = data.get('total_count', 0)
            except:
                news_count = 0

            status = "有效" if age_seconds <= CACHE_TTL_SECONDS else "过期"

            cache_files.append({
                'filename': filename,
                'size': file_size,
                'age_minutes': age_minutes,
                'status': status,
                'news_count': news_count
            })

    # 按修改时间排序
    cache_files.sort(key=lambda x: x['age_minutes'])

    for cf in cache_files:
        print(f"  {cf['filename']:<40} {cf['size']:>6.2f}KB  {cf['age_minutes']:>5.1f}分钟前  {cf['news_count']}条新闻  [{cf['status']}]")

    print("-" * 60)
    print(f"总计: {len(cache_files)} 个缓存文件, {total_size:.2f} KB")

def print_news_summary(news_list, stock_name):
    """打印新闻摘要"""
    print("\n" + "="*80)
    print(f"【{stock_name} 相关新闻】")
    print("="*80)

    if not news_list:
        print("未获取到相关新闻")
        return

    print(f"\n共获取到 {len(news_list)} 条新闻\n")

    for idx, item in enumerate(news_list[:15], 1):
        print(f"{idx:2}. 【{item.get('source', '未知来源')}】")
        print(f"   标题: {item['title']}")
        if item.get('published'):
            print(f"   时间: {item['published']}")
        if item.get('summary'):
            summary = item['summary'][:100] + '...' if len(item['summary']) > 100 else item['summary']
            print(f"   摘要: {summary}")
        print(f"   链接: {item['link'][:80]}...")
        print("-" * 70)

# ==================== 批量获取功能 ====================
def batch_get_stock_news(stocks, max_results=10):
    """
    批量获取多只股票的新闻
    :param stocks: 股票列表，格式 [{'code': '600519', 'name': '贵州茅台'}, ...]
    :param max_results: 每只股票最大结果数
    :return: 结果字典
    """
    results = {}

    print("\n" + "="*80)
    print("批量获取股票新闻")
    print("="*80)

    for stock in stocks:
        code = stock.get('code')
        name = stock.get('name')

        print(f"\n正在获取 {name}({code}) 的新闻...")

        news = get_stock_news_rss(code, name, max_results=max_results)
        results[f"{code}_{name}"] = {
            'stock_code': code,
            'stock_name': name,
            'news_count': len(news),
            'news': news
        }

        print(f"  ✓ 获取到 {len(news)} 条新闻")

        # 避免请求过快
        time.sleep(1)

    return results

# ==================== 主程序 ====================
if __name__ == "__main__":
    # 安装依赖: pip install feedparser

    print("="*80)
    print("Google News RSS 股票新闻获取器（带5分钟缓存）")
    print("="*80)

    # 初始化缓存目录
    ensure_cache_dir()

    # 清理过期缓存
    print("\n清理过期缓存...")
    clear_expired_cache()

    # 示例1：获取贵州茅台新闻
    print("\n" + "="*80)
    print("示例1：获取贵州茅台新闻")
    print("="*80)

    # 第一次获取（从API）
    print("\n第一次获取（从API）：")
    start_time = time.time()
    maotai_news = get_stock_news_rss('600519', '贵州茅台', max_results=10)
    first_time = time.time() - start_time
    print(f"第一次耗时: {first_time:.2f}秒")

    # 第二次获取（从缓存）
    print("\n第二次获取（从缓存，5分钟内）：")
    start_time = time.time()
    maotai_news_cached = get_stock_news_rss('600519', '贵州茅台', max_results=10)
    second_time = time.time() - start_time
    print(f"第二次耗时: {second_time:.2f}秒")

    if first_time > 0 and second_time > 0:
        print(f"\n性能提升: {first_time/second_time:.1f}倍")

    # 打印新闻摘要
    print_news_summary(maotai_news, '贵州茅台')

    # 示例2：批量获取多只股票新闻
    print("\n" + "="*80)
    print("示例2：批量获取多只股票新闻")
    print("="*80)

    stocks = [
        {'code': '600519', 'name': '贵州茅台'},
        {'code': '000858', 'name': '五粮液'},
        {'code': '601318', 'name': '中国平安'},
    ]

    batch_results = batch_get_stock_news(stocks, max_results=8)

    # 打印批量结果统计
    print("\n" + "="*80)
    print("批量获取统计")
    print("="*80)
    for key, value in batch_results.items():
        print(f"{value['stock_name']}({value['stock_code']}): {value['news_count']} 条新闻")

    # 示例3：查看缓存信息
    print("\n" + "="*80)
    print("示例3：查看缓存信息")
    print("="*80)
    get_cache_info()

    # 示例4：强制刷新（忽略缓存）
    print("\n" + "="*80)
    print("示例4：强制刷新（忽略缓存）")
    print("="*80)

    print("使用缓存获取:")
    news_cached = get_stock_news_rss('600519', '贵州茅台', max_results=5)
    print(f"缓存模式: {len(news_cached)} 条新闻")

    print("\n禁用缓存获取:")
    news_fresh = get_stock_news_rss('600519', '贵州茅台', max_results=5, use_cache=False)
    print(f"实时模式: {len(news_fresh)} 条新闻")
