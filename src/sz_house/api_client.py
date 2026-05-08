"""二手房成交数据 API 客户端

数据来源: https://ershoufangdata.com

API 端点 (从 JS 源码分析):
  - 小区提示: GET /api/community/tips?city=sz
  - 成交记录: GET /api/sell/info?community={name}&stime={start}&etime={end}&sort={field}&city=sz&order={asc/desc}

注意: 该API对请求来源有校验，目前从外部调用返回502。
可能需要通过浏览器或模拟浏览器环境访问。
"""

import time
from typing import Optional

import httpx
from loguru import logger

from .models import TransactionRecord
from .storage import save_transactions

API_BASE = "https://api.ershoufangdata.com"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36",
    "Referer": "https://ershoufangdata.com/",
    "Origin": "https://ershoufangdata.com",
    "Accept": "application/json, text/javascript, */*; q=0.01",
}


def get_community_tips(city: str = "sz") -> list[str]:
    """获取小区名称提示列表（自动补全用）"""
    url = f"{API_BASE}/api/community/tips?city={city}"
    with httpx.Client(headers=HEADERS, timeout=30) as client:
        resp = client.get(url)
        resp.raise_for_status()
        data = resp.json()
        return [item["Title"] for item in data.get("data", [])]


def get_sell_info(
    community: str,
    city: str = "sz",
    stime: str = "2012-01-01",
    etime: str = "2026-12-31",
    sort: str = "Dealdate",
    order: str = "desc",
) -> list[TransactionRecord]:
    """获取小区历史成交记录

    返回字段: Title, Square, UnitPrice, TotalPrice, Dealdate,
              Years, Housetype, Direction, Floor, Status, Source
    """
    url = (
        f"{API_BASE}/api/sell/info"
        f"?community={community}&stime={stime}&etime={etime}"
        f"&sort={sort}&city={city}&order={order}"
    )

    with httpx.Client(headers=HEADERS, timeout=30) as client:
        resp = client.get(url)
        resp.raise_for_status()
        data = resp.json()
        records_raw = data.get("data", [])

    records = []
    for item in records_raw:
        try:
            unit_price = float(item.get("UnitPrice", 0)) if item.get("UnitPrice") else None
            total_price = float(item.get("TotalPrice", 0)) if item.get("TotalPrice") else None
            area = float(item.get("Square", 0)) if item.get("Square") else None

            record = TransactionRecord(
                community_name=community,
                title=item.get("Title"),
                area=area,
                unit_price=unit_price,
                total_price=total_price,
                deal_date=item.get("Dealdate"),
                build_year=item.get("Years"),
                house_type=item.get("Housetype"),
                direction=item.get("Direction"),
                floor=item.get("Floor"),
                decoration=item.get("Status"),
            )
            records.append(record)
        except (ValueError, TypeError) as e:
            logger.debug(f"解析成交记录失败: {e}")
            continue

    return records


def fetch_and_save_transactions(
    community_names: list[str],
    delay: float = 1.0,
) -> int:
    """批量获取并保存成交记录"""
    total_new = 0

    for name in community_names:
        try:
            records = get_sell_info(name)
            if records:
                new = save_transactions(records)
                total_new += new
                logger.info(f"  {name}: {len(records)} 条成交, 新增 {new}")
            else:
                logger.debug(f"  {name}: 无成交记录")
            time.sleep(delay)
        except Exception as e:
            logger.warning(f"  {name} 获取失败: {e}")
            continue

    return total_new


def check_api_available() -> bool:
    """检测API是否可用"""
    try:
        with httpx.Client(headers=HEADERS, timeout=10) as client:
            resp = client.get(f"{API_BASE}/api/community/tips?city=sz")
            if resp.status_code == 502:
                logger.warning("API返回502，后端暂不可用")
                return False
            return resp.status_code == 200
    except Exception as e:
        logger.warning(f"API不可用: {e}")
        return False
