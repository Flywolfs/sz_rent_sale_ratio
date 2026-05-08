"""SQLite 存储层"""

import sqlite3
import json
from pathlib import Path
from typing import Optional

from loguru import logger

from .models import Community, TransactionRecord, RentalRecord

DB_PATH = Path(__file__).parent.parent.parent / "data" / "sz_house.db"


def get_conn() -> sqlite3.Connection:
    """获取数据库连接"""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    return conn


def init_db():
    """初始化数据库表"""
    conn = get_conn()
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS communities (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            district TEXT,
            subdistrict TEXT,
            address TEXT,
            avg_price REAL,
            price_change_pct REAL,
            build_year INTEGER,
            listing_count INTEGER,
            rental_count INTEGER,
            building_count INTEGER,
            unit_count INTEGER,
            property_company TEXT,
            developer TEXT,
            building_type TEXT,
            green_rate REAL,
            plot_ratio REAL,
            fang_id TEXT,
            source TEXT DEFAULT 'fang.com',
            crawled_at TEXT,
            UNIQUE(name, district, source)
        );

        CREATE INDEX IF NOT EXISTS idx_comm_name ON communities(name);
        CREATE INDEX IF NOT EXISTS idx_comm_district ON communities(district);
        CREATE INDEX IF NOT EXISTS idx_comm_price ON communities(avg_price);

        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            community_name TEXT NOT NULL,
            title TEXT,
            area REAL,
            unit_price REAL,
            total_price REAL,
            deal_date TEXT,
            build_year TEXT,
            house_type TEXT,
            direction TEXT,
            floor TEXT,
            decoration TEXT,
            source TEXT DEFAULT 'ershoufangdata',
            crawled_at TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_txn_comm ON transactions(community_name);
        CREATE INDEX IF NOT EXISTS idx_txn_date ON transactions(deal_date);
        CREATE INDEX IF NOT EXISTS idx_txn_price ON transactions(unit_price);

        CREATE TABLE IF NOT EXISTS rentals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            community_name TEXT NOT NULL,
            layout TEXT,
            area REAL,
            monthly_rent REAL,
            source TEXT,
            crawled_at TEXT
        );

        CREATE INDEX IF NOT EXISTS idx_rent_comm ON rentals(community_name);

        CREATE TABLE IF NOT EXISTS crawl_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            task TEXT NOT NULL,
            started_at TEXT,
            finished_at TEXT,
            items_crawled INTEGER DEFAULT 0,
            items_new INTEGER DEFAULT 0,
            status TEXT DEFAULT 'running',
            error TEXT
        );
    """)
    conn.commit()
    conn.close()
    logger.info(f"数据库初始化完成: {DB_PATH}")


def save_communities(communities: list[Community]) -> int:
    """保存小区信息，返回新增数量"""
    conn = get_conn()
    new_count = 0
    updated_count = 0

    for c in communities:
        row = conn.execute(
            "SELECT id FROM communities WHERE name=? AND district=? AND source=?",
            (c.name, c.district, c.source),
        ).fetchone()

        if row:
            # 更新已有记录
            conn.execute(
                """UPDATE communities SET
                    subdistrict=?, address=?, avg_price=?, price_change_pct=?,
                    build_year=?, listing_count=?, rental_count=?,
                    building_count=?, unit_count=?, property_company=?,
                    developer=?, building_type=?, green_rate=?, plot_ratio=?,
                    fang_id=?, crawled_at=?
                WHERE id=?""",
                (
                    c.subdistrict,
                    c.address,
                    c.avg_price,
                    c.price_change_pct,
                    c.build_year,
                    c.listing_count,
                    c.rental_count,
                    c.building_count,
                    c.unit_count,
                    c.property_company,
                    c.developer,
                    c.building_type,
                    c.green_rate,
                    c.plot_ratio,
                    c.fang_id,
                    c.crawled_at,
                    row["id"],
                ),
            )
            updated_count += 1
        else:
            conn.execute(
                """INSERT INTO communities
                (name, district, subdistrict, address, avg_price, price_change_pct,
                 build_year, listing_count, rental_count, building_count, unit_count,
                 property_company, developer, building_type, green_rate, plot_ratio,
                 fang_id, source, crawled_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    c.name,
                    c.district,
                    c.subdistrict,
                    c.address,
                    c.avg_price,
                    c.price_change_pct,
                    c.build_year,
                    c.listing_count,
                    c.rental_count,
                    c.building_count,
                    c.unit_count,
                    c.property_company,
                    c.developer,
                    c.building_type,
                    c.green_rate,
                    c.plot_ratio,
                    c.fang_id,
                    c.source,
                    c.crawled_at,
                ),
            )
            new_count += 1

    conn.commit()
    conn.close()
    logger.info(f"社区保存: 新增 {new_count}, 更新 {updated_count}")
    return new_count


def save_transactions(records: list[TransactionRecord]) -> int:
    """保存成交记录，返回新增数量"""
    conn = get_conn()
    new_count = 0

    for r in records:
        # 去重：同一社区+标题+成交日期
        existing = conn.execute(
            "SELECT id FROM transactions WHERE community_name=? AND title=? AND deal_date=?",
            (r.community_name, r.title, r.deal_date),
        ).fetchone()

        if existing:
            continue

        conn.execute(
            """INSERT INTO transactions
            (community_name, title, area, unit_price, total_price, deal_date,
             build_year, house_type, direction, floor, decoration, source, crawled_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                r.community_name,
                r.title,
                r.area,
                r.unit_price,
                r.total_price,
                r.deal_date,
                r.build_year,
                r.house_type,
                r.direction,
                r.floor,
                r.decoration,
                r.source,
                r.crawled_at,
            ),
        )
        new_count += 1

    conn.commit()
    conn.close()
    logger.info(f"成交记录保存: 新增 {new_count}")
    return new_count


def get_communities(district: Optional[str] = None, limit: int = 100) -> list[dict]:
    """查询小区"""
    conn = get_conn()
    if district:
        rows = conn.execute(
            "SELECT * FROM communities WHERE district=? ORDER BY avg_price DESC LIMIT ?",
            (district, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM communities ORDER BY avg_price DESC LIMIT ?", (limit,)
        ).fetchall()
    conn.close()
    return [dict(r) for r in rows]


def get_community_names() -> list[str]:
    """获取所有小区名称"""
    conn = get_conn()
    rows = conn.execute("SELECT DISTINCT name FROM communities ORDER BY name").fetchall()
    conn.close()
    return [r["name"] for r in rows]


def get_community_count() -> int:
    """获取小区总数"""
    conn = get_conn()
    row = conn.execute("SELECT COUNT(*) as cnt FROM communities").fetchone()
    conn.close()
    return row["cnt"]
