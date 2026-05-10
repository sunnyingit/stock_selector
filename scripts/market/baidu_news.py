#!/usr/bin/env python3
"""百度热搜榜单爬虫 - 支持多榜单、分批获取、JSON输出"""

import requests
from bs4 import BeautifulSoup
import json
from typing import List, Dict, Optional
import sys
import time
import argparse


class BaiduHotSearchScraper:
    """百度热搜榜单爬虫类 - 以热度元素为锚点，确保数据准确匹配"""

    BOARD_TYPES = {
        'realtime': '实时热搜榜',
        'civil': '民生榜',
        'finance': '财经榜',
        'novel': '小说榜',
        'movie': '电影榜',
        'teleplay': '电视剧榜',
        'car': '汽车榜',
        'game': '游戏榜',
    }

    def __init__(self):
        self.base_url = "https://top.baidu.com/board"
        self.headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
            'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8',
            'Accept-Language': 'zh-CN,zh;q=0.9,en;q=0.8',
            'Connection': 'keep-alive',
            'Referer': 'https://www.baidu.com/'
        }

    def get_board_data(self, board_type: str = 'realtime', offset: int = 0, limit: int = 30) -> Optional[List[Dict]]:
        """
        获取指定榜单数据

        Args:
            board_type: 榜单类型 (realtime/civil/finance/novel/movie/teleplay/car/game)
            offset: 跳过的数据条数(默认0)
            limit: 返回的数据条数(默认30)

        Returns:
            榜单数据列表，每条包含: rank, title, hot, url, desc
        """
        if board_type not in self.BOARD_TYPES:
            print(f"不支持的榜单类型: {board_type}，可选: {', '.join(self.BOARD_TYPES.keys())}", file=sys.stderr)
            return None

        try:
            params = {'tab': board_type}
            resp = requests.get(self.base_url, headers=self.headers, params=params, timeout=15)
            resp.raise_for_status()
            resp.encoding = 'utf-8'

            soup = BeautifulSoup(resp.text, 'html.parser')

            # 核心策略: 以热度元素为锚点，因为热度最准确且唯一
            hot_elements = soup.find_all('div', class_='hot-index_1Bl1a')

            if not hot_elements:
                # 尝试备用选择器（百度可能更新class名）
                hot_elements = soup.find_all('div', class_=lambda x: x and 'hot-index' in str(x))

            if not hot_elements:
                print(f"未找到热度数据，百度页面结构可能已变化", file=sys.stderr)
                return None

            results = []

            for idx, hot_elem in enumerate(hot_elements):
                try:
                    # 向上查找包含完整信息的容器
                    container = hot_elem.find_parent('div', class_=lambda x: x and 'content' in x.lower())
                    if not container:
                        container = hot_elem.find_parent('div')
                        if container:
                            container = container.find_parent('div')

                    if not container:
                        continue

                    # 查找标题
                    title_elem = container.find('div', class_='c-single-text-ellipsis')
                    title = title_elem.get_text(strip=True) if title_elem else ""
                    if not title:
                        continue

                    # 查找链接
                    link_elem = container.find('a', href=True)
                    url = link_elem.get('href', '') if link_elem else ""
                    if not url:
                        url = f"https://www.baidu.com/s?wd={title}&rsv_spt=1"
                    elif not url.startswith('http'):
                        url = 'https://www.baidu.com' + url

                    # 获取热度值
                    hot = hot_elem.get_text(strip=True)

                    # 获取描述
                    desc_elem = container.find('div', class_='intro')
                    if not desc_elem:
                        desc_elem = container.find('div', class_=lambda x: x and 'desc' in str(x).lower())
                    desc = desc_elem.get_text(strip=True) if desc_elem else ""

                    results.append({
                        'rank': idx + 1,
                        'title': title,
                        'hot': hot,
                        'url': url,
                        'desc': desc
                    })

                except Exception:
                    continue

            if not results:
                print("未能提取到有效数据", file=sys.stderr)
                return None

            # 根据 offset 和 limit 返回指定范围
            end = min(offset + limit, len(results))
            return results[offset:end] if offset < len(results) else None

        except requests.exceptions.ConnectionError:
            print("网络连接失败: 无法访问百度热搜，请检查网络设置", file=sys.stderr)
            return None
        except requests.exceptions.Timeout:
            print("请求超时: 百度热搜响应超时", file=sys.stderr)
            return None
        except requests.exceptions.RequestException as e:
            print(f"请求失败: {e}", file=sys.stderr)
            return None
        except Exception as e:
            print(f"解析失败: {e}", file=sys.stderr)
            return None

    def get_multiple_boards(self, board_types: List[str], limit: int = 30) -> Dict[str, List[Dict]]:
        """
        获取多个榜单数据

        Args:
            board_types: 榜单类型列表
            limit: 每个榜单获取条数

        Returns:
            {board_type: [数据列表]}
        """
        all_data = {}
        for bt in board_types:
            data = self.get_board_data(bt, limit=limit)
            if data:
                all_data[bt] = data
                board_name = self.BOARD_TYPES.get(bt, bt)
                print(f"✓ {board_name}: 获取 {len(data)} 条", file=sys.stderr)
            else:
                print(f"✗ {self.BOARD_TYPES.get(bt, bt)}: 获取失败", file=sys.stderr)
            time.sleep(1)  # 间隔请求避免被限流
        return all_data


def main():
    """命令行入口"""
    parser = argparse.ArgumentParser(description='百度热搜榜单爬虫')
    parser.add_argument('--board', default='finance',
                        choices=list(BaiduHotSearchScraper.BOARD_TYPES.keys()),
                        help='榜单类型 (默认: finance)')
    parser.add_argument('--boards', nargs='+',
                        choices=list(BaiduHotSearchScraper.BOARD_TYPES.keys()),
                        help='同时获取多个榜单 (如: --boards finance realtime civil)')
    parser.add_argument('--limit', type=int, default=30, help='每个榜单获取条数 (默认: 30)')
    parser.add_argument('--offset', type=int, default=0, help='跳过前N条 (默认: 0)')
    parser.add_argument('--output', help='输出文件路径 (JSON格式)')

    args = parser.parse_args()
    scraper = BaiduHotSearchScraper()

    if args.boards:
        # 多榜单模式
        all_data = scraper.get_multiple_boards(args.boards, limit=args.limit)
        if all_data:
            output = {
                'timestamp': time.strftime('%Y-%m-%d %H:%M:%S'),
                'boards': all_data,
                'total_count': sum(len(v) for v in all_data.values())
            }
            if args.output:
                with open(args.output, 'w', encoding='utf-8') as f:
                    json.dump(output, f, ensure_ascii=False, indent=2)
                print(f"已保存到 {args.output}，共 {output['total_count']} 条", file=sys.stderr)
            else:
                print(json.dumps(output, ensure_ascii=False, indent=2))
        else:
            print("所有榜单获取失败", file=sys.stderr)
            sys.exit(1)
    else:
        # 单榜单模式
        data = scraper.get_board_data(board_type=args.board, offset=args.offset, limit=args.limit)
        if data:
            if args.output:
                with open(args.output, 'w', encoding='utf-8') as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
                print(f"已保存 {len(data)} 条数据到 {args.output}", file=sys.stderr)
            else:
                print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            print("获取数据失败", file=sys.stderr)
            sys.exit(1)


if __name__ == "__main__":
    main()
