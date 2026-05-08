"""房天下深圳小区信息爬虫

数据来源: https://sz.esf.fang.com/housing/

列表页提供字段:
  - 小区名称, 区域-商圈, 地址, 在售套数, 建成年份, 均价, 涨跌幅

详情页提供额外字段 (需浏览器渲染):
  - 楼栋总数, 房屋总数, 建筑类型, 物业公司, 开发商, 绿化率, 容积率
"""

import re
import time
import random
from typing import Optional

import httpx
from bs4 import BeautifulSoup
from loguru import logger
from tqdm import tqdm

from .models import Community
from .storage import save_communities

# 深圳各区及对应的房天下URL参数
DISTRICTS = {
    "龙岗": "3",
    "龙华区": "10",
    "宝安": "2",
    "南山": "5",
    "福田": "4",
    "罗湖": "6",
    "坪山区": "11",
    "光明区": "12",
    "盐田": "7",
    "大鹏新区": "8",
}

BASE_URL = "https://sz.esf.fang.com"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Referer": "https://sz.esf.fang.com/",
}


def build_list_url(
    district: Optional[str] = None,
    page: int = 1,
    house_type: str = "0",
    price_range: str = "0",
    age_range: str = "0",
) -> str:
    """构建房天下小区列表页URL

    URL模式: https://sz.esf.fang.com/housing/__{district}_{price}_{age}_{type}_{sort}_{page}_{}_{}/

    观察到的参数位置:
      __0_0_0_0_2_0_0_0/  表示 page 2, 其他默认
    """
    d = DISTRICTS.get(district, "0") if district else "0"
    # 参数: district, price_range, age_range, house_type, sort(2=按房源量), page, 0, 0
    return f"{BASE_URL}/housing/__{d}_{price_range}_{age_range}_{house_type}_2_{page}_0_0_0/"


def get_total_pages(html: str) -> int:
    """从页面HTML中解析总页数"""
    # 查找分页信息，如 "共100页"
    match = re.search(r"共\s*(\d+)\s*页", html)
    if match:
        return int(match.group(1))

    # 备用：查找末页链接
    match = re.search(r"/housing/__\d+_\d+_\d+_\d+_\d+_(\d+)_\d+_\d+/", html)
    if match:
        return int(match.group(1))

    return 1


def parse_list_page(html: str) -> list[Community]:
    """解析小区列表页HTML"""
    soup = BeautifulSoup(html, "lxml")
    communities = []

    # 找到小区列表区域
    # 房天下列表页的每个小区通常在 div.houseList 或特定的表格/列表中
    # 从之前的分析看，小区信息以结构化方式呈现

    # 方法1: 查找包含小区链接的容器
    items = soup.select(".houseList .list")
    if not items:
        # 方法2: 查找楼盘链接
        items = soup.select("a[href*='/loupan/']")

    # 更稳健的方法：直接从文本中正则提取
    # 页面中的小区数据以特定格式排列
    text = soup.get_text("\n", strip=True)

    # 尝试使用正则从页面提取结构化数据
    # 房天下的列表页中，每个小区条目通常包含：
    # 小区名 -> 区域-商圈 -> 地址 -> 在售套数 -> 建成年份 -> 均价 -> 涨幅

    # 先尝试查找所有楼盘链接
    loupan_links = soup.select("a[href*='/loupan/']")
    seen = set()

    for link in loupan_links:
        href = link.get("href", "")
        name = link.get_text(strip=True)

        # 跳过非小区名称的链接（如数字、空链接）
        if not name or name.isdigit() or len(name) < 2:
            continue

        # 提取小区ID
        fang_id_match = re.search(r"/loupan/(\d+)\.htm", href)
        if not fang_id_match:
            continue
        fang_id = fang_id_match.group(1)

        if fang_id in seen or name in seen:
            continue
        seen.add(fang_id)
        seen.add(name)

        # 查找配套信息（在链接附近的父容器中）
        parent = link.parent
        if parent:
            parent = parent.parent  # 上溯到更外层

        comm = Community(
            name=name,
            district="",
            subdistrict="",
            fang_id=fang_id,
        )
        communities.append(comm)

    # 如果上面的方法没找到，用正则从全文提取
    if not communities:
        communities = _parse_by_regex(text)

    logger.debug(f"从页面解析到 {len(communities)} 个小区")
    return communities


def _parse_by_regex(text: str) -> list[Community]:
    """备选方案：使用正则从文本中提取小区信息"""
    communities = []

    # 匹配小区名 + 区域-商圈 的模式
    # 例: "红树西岸南山-华侨城沙河东路与滨海大道交汇处297套2004年建成168151元/㎡↓2.81%"
    pattern = re.compile(
        r"(?P<name>[^\s\d]{2,20}?)\s*"  # 小区名
        r"(?P<district>[^\s-]{2,4})-(?P<subdistrict>[^\s]{2,6})\s*"  # 区域-商圈
        r"(?P<address>[^\d]{5,60}?)"  # 地址
        r"(?P<listing>\d+)套\s*"  # 在售套数
        r"(?P<year>\d{4})?年建成\s*"  # 建造年份
        r"(?P<price>[\d,]+)元/㎡\s*"  # 均价
        r"(?P<change>[↑↓][\d.]+%)?",  # 涨跌幅
    )

    for match in pattern.finditer(text):
        try:
            price_str = match.group("price").replace(",", "")
            change_str = match.group("change") or ""
            change_val = None
            if change_str:
                change_match = re.search(r"([\d.]+)%", change_str)
                if change_match:
                    change_val = float(change_match.group(1))
                    if "↓" in change_str:
                        change_val = -change_val

            comm = Community(
                name=match.group("name"),
                district=match.group("district"),
                subdistrict=match.group("subdistrict"),
                address=match.group("address").strip(),
                avg_price=float(price_str) if price_str else None,
                price_change_pct=change_val,
                build_year=int(match.group("year")) if match.group("year") else None,
                listing_count=int(match.group("listing")),
            )
            communities.append(comm)
        except (ValueError, AttributeError) as e:
            logger.debug(f"解析小区失败: {e}")
            continue

    return communities


def scrape_list_page(url: str, client: httpx.Client) -> tuple[list[Community], str]:
    """抓取单个列表页"""
    resp = client.get(url, timeout=30)
    resp.raise_for_status()
    html = resp.text

    communities = parse_list_page(html)
    return communities, html


def scrape_district(
    district: str,
    client: httpx.Client,
    max_pages: int = 5,
    delay: float = 1.0,
) -> int:
    """抓取指定区域的小区列表

    Returns: 新增小区数量
    """
    logger.info(f"开始抓取区域: {district}")

    # 先获取第一页确定总页数
    first_url = build_list_url(district, page=1)
    logger.debug(f"第一页URL: {first_url}")

    try:
        communities, html = scrape_list_page(first_url, client)
        total_pages = min(get_total_pages(html), max_pages)
        logger.info(f"{district} 共 {total_pages} 页 (最多抓取 {max_pages} 页)")
    except Exception as e:
        logger.error(f"获取{district}首页失败: {e}")
        return 0

    all_communities = communities
    time.sleep(delay)

    # 抓取后续页面
    for page in range(2, total_pages + 1):
        url = build_list_url(district, page=page)
        try:
            communities, _ = scrape_list_page(url, client)
            all_communities.extend(communities)
            logger.debug(f"  第{page}页: {len(communities)} 个小区")
            time.sleep(delay + random.uniform(0, 0.5))
        except Exception as e:
            logger.warning(f"  第{page}页失败: {e}")
            continue

    # 批量保存
    if all_communities:
        # 设置区域信息
        for c in all_communities:
            if not c.district:
                c.district = district
        new_count = save_communities(all_communities)
        logger.info(f"{district}: 共 {len(all_communities)} 个小区, 新增 {new_count}")
        return new_count

    return 0


def scrape_all(
    max_pages_per_district: int = 5,
    delay: float = 1.5,
) -> dict:
    """抓取深圳所有区域的小区信息"""
    results = {}

    with httpx.Client(headers=HEADERS, timeout=30, follow_redirects=True) as client:
        for district in tqdm(list(DISTRICTS.keys()), desc="区域进度"):
            try:
                new = scrape_district(district, client, max_pages=max_pages_per_district, delay=delay)
                results[district] = new
            except Exception as e:
                logger.error(f"区域 {district} 抓取失败: {e}")
                results[district] = 0

    total_new = sum(results.values())
    logger.info(f"全部完成: 新增 {total_new} 个小区")
    return results
