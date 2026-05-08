"""深圳房产数据采集工具

数据来源:
  - 房天下 (fang.com): 小区基本信息
  - 二手房数据平台 (ershoufangdata.com): 历史成交记录
  - 行舟深房小程序: 真实成交和租金 (待接入)
"""

from .models import Community, TransactionRecord, RentalRecord
from .storage import (
    init_db,
    save_communities,
    save_transactions,
    get_communities,
    get_community_names,
    get_community_count,
)
from .fang_scraper import scrape_all, scrape_district
from .api_client import (
    get_sell_info,
    fetch_and_save_transactions,
    check_api_available,
)
from .miniprogram_bridge import MiniProgramBridge

__all__ = [
    "Community",
    "TransactionRecord",
    "RentalRecord",
    "init_db",
    "save_communities",
    "save_transactions",
    "get_communities",
    "get_community_names",
    "get_community_count",
    "scrape_all",
    "scrape_district",
    "get_sell_info",
    "fetch_and_save_transactions",
    "check_api_available",
    "MiniProgramBridge",
]
