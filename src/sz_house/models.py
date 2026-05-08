"""数据模型定义"""

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional


@dataclass
class Community:
    """小区基本信息"""

    name: str  # 小区名称
    district: str  # 区域（如 南山）
    subdistrict: str  # 商圈（如 华侨城）
    address: Optional[str] = None  # 地址
    avg_price: Optional[float] = None  # 参考均价（元/㎡）
    price_change_pct: Optional[float] = None  # 均价环比涨跌幅
    build_year: Optional[int] = None  # 建造年份
    listing_count: Optional[int] = None  # 在售套数
    rental_count: Optional[int] = None  # 在租套数
    building_count: Optional[int] = None  # 楼栋总数
    unit_count: Optional[int] = None  # 房屋总数
    property_company: Optional[str] = None  # 物业公司
    developer: Optional[str] = None  # 开发商
    building_type: Optional[str] = None  # 建筑类型
    green_rate: Optional[float] = None  # 绿化率
    plot_ratio: Optional[float] = None  # 容积率
    fang_id: Optional[str] = None  # 房天下小区ID
    source: str = "fang.com"  # 数据来源
    crawled_at: str = field(default_factory=lambda: datetime.now().isoformat())


@dataclass
class TransactionRecord:
    """成交记录"""

    community_name: str  # 小区名称
    title: Optional[str] = None  # 房源标题
    area: Optional[float] = None  # 面积（㎡）
    unit_price: Optional[float] = None  # 成交均价（元/㎡）
    total_price: Optional[float] = None  # 成交总价（万元）
    deal_date: Optional[str] = None  # 成交日期
    build_year: Optional[str] = None  # 建造年代
    house_type: Optional[str] = None  # 户型
    direction: Optional[str] = None  # 朝向
    floor: Optional[str] = None  # 楼层
    decoration: Optional[str] = None  # 装修
    source: str = "ershoufangdata"  # 数据来源
    crawled_at: str = field(default_factory=lambda: datetime.now().isoformat())


@dataclass
class RentalRecord:
    """租金记录"""

    community_name: str
    layout: Optional[str] = None  # 户型
    area: Optional[float] = None  # 面积（㎡）
    monthly_rent: Optional[float] = None  # 月租金（元）
    source: str = ""
    crawled_at: str = field(default_factory=lambda: datetime.now().isoformat())
