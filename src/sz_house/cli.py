"""命令行入口 - 深圳小区数据查询与筛选"""

import sys
from pathlib import Path

import click
import pandas as pd
from loguru import logger

# 配置日志
logger.remove()
logger.add(sys.stderr, format="<green>{time:HH:mm:ss}</green> | <level>{message}</level>", level="INFO")

# 项目根目录
PROJECT_ROOT = Path(__file__).parent.parent.parent
DATA_DIR = PROJECT_ROOT / "data"
DB_PATH = DATA_DIR / "sz_house.db"


def get_conn():
    import sqlite3
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row
    return conn


@click.group()
@click.version_option(version="0.1.0")
def cli():
    """深圳房产数据采集工具 - 小区信息 / 租售比分析

    数据来源: 房天下 (fang.com)
    成交数据: 行舟深房小程序 (手动查询)
    """


@cli.command()
def stats():
    """查看各区域数据统计"""
    conn = get_conn()
    rows = conn.execute(
        "SELECT district, COUNT(*) as cnt, "
        "COUNT(CASE WHEN build_year IS NOT NULL THEN 1 END) as with_year "
        "FROM communities GROUP BY district ORDER BY cnt DESC"
    ).fetchall()
    total = conn.execute("SELECT COUNT(*) FROM communities").fetchone()[0]
    conn.close()

    click.echo(f"\n深圳小区数据总计: {total} 条\n")
    click.echo(f"{'区域':10s} {'小区数':>6s} {'有年份':>6s} {'完整率':>6s}")
    click.echo("-" * 32)
    for r in rows:
        pct = f"{r['with_year']*100//r['cnt']}%" if r['cnt'] > 0 else "-"
        click.echo(f"{r['district']:10s} {r['cnt']:>6d} {r['with_year']:>6d} {pct:>6s}")
    click.echo("-" * 32)
    click.echo(f"{'合计':10s} {total:>6d}")


@cli.command()
@click.option("--district", "-d", default=None, help="筛选区域 (如 南山、福田、龙岗)")
@click.option("--subdistrict", "-s", default=None, help="筛选商圈 (如 华侨城、后海)")
@click.option("--year-from", "-yf", type=int, default=None, help="建成年份起始 (含)")
@click.option("--year-to", "-yt", type=int, default=None, help="建成年份截止 (含)")
@click.option("--type", "-t", "ptype", default=None, help="类型筛选 (住宅/别墅/写字楼/商铺)")
@click.option("--min-stock", "-ms", type=int, default=None, help="最小在售套数")
@click.option("--limit", "-l", type=int, default=100, help="输出条数上限 (默认100)")
@click.option("--export", "-e", type=click.Path(), default=None, help="导出到CSV文件")
def filter(district, subdistrict, year_from, year_to, ptype, min_stock, limit, export):
    """按条件筛选小区，用于准备行舟深房小程序查询清单

    例: sz-house filter -d 南山 -s 后海 -yf 2015 -yt 2022 --type 住宅 --min-stock 10
    """
    conn = get_conn()

    conditions = ["1=1"]
    params = []

    if district:
        conditions.append("district = ?")
        params.append(district)
    if subdistrict:
        conditions.append("subdistrict LIKE ?")
        params.append(f"%{subdistrict}%")
    if year_from is not None:
        conditions.append("build_year >= ?")
        params.append(year_from)
    if year_to is not None:
        conditions.append("build_year <= ?")
        params.append(year_to)
    if ptype:
        conditions.append("property_type = ?")
        params.append(ptype)
    if min_stock is not None:
        conditions.append("listing_count >= ?")
        params.append(min_stock)

    where = " AND ".join(conditions)
    query = f"SELECT name, district, subdistrict, property_type, listing_count, build_year, address FROM communities WHERE {where} ORDER BY district, build_year DESC, listing_count DESC LIMIT ?"
    params.append(limit)

    rows = conn.execute(query, params).fetchall()
    total = conn.execute(f"SELECT COUNT(*) FROM communities WHERE {where}", params[:-1]).fetchone()[0]
    conn.close()

    if not rows:
        click.echo("无匹配结果，请放宽筛选条件")
        return

    click.echo(f"\n匹配 {total} 条 (显示前 {min(limit, len(rows))} 条):\n")
    click.echo(f"{'小区名称':18s} {'区域':6s} {'商圈':10s} {'类型':6s} {'年代':>6s} {'在售':>5s}")
    click.echo("-" * 65)

    for r in rows:
        year = str(r["build_year"]) if r["build_year"] else ""
        stock = str(r["listing_count"]) if r["listing_count"] else ""
        sd = (r["subdistrict"] or "")[:8]
        click.echo(f"{r['name'][:16]:18s} {r['district'] or '':6s} {sd:10s} "
                   f"{r['property_type'] or '':6s} {year:>6s} {stock:>5s}")

    if export:
        df = pd.DataFrame([dict(r) for r in rows])
        df.to_csv(export, index=False, encoding="utf-8-sig")
        click.echo(f"\n已导出到: {export}")


@cli.command()
@click.argument("keyword", required=False)
def list(keyword: str | None):
    """列出小区 (可按名称搜索)"""
    conn = get_conn()

    if keyword:
        rows = conn.execute(
            "SELECT name, district, subdistrict, property_type, build_year, listing_count "
            "FROM communities WHERE name LIKE ? ORDER BY district, listing_count DESC LIMIT 50",
            (f"%{keyword}%",),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT name, district, subdistrict, property_type, build_year, listing_count "
            "FROM communities ORDER BY district, listing_count DESC LIMIT 50"
        ).fetchall()
    conn.close()

    click.echo(f"\n{'小区名称':20s} {'区域':6s} {'商圈':10s} {'类型':6s} {'年代':>6s} {'在售':>5s}")
    click.echo("-" * 65)
    for r in rows:
        year = str(r["build_year"]) if r["build_year"] else ""
        stock = str(r["listing_count"]) if r["listing_count"] else ""
        click.echo(f"{r['name'][:18]:20s} {r['district'] or '':6s} "
                   f"{(r['subdistrict'] or '')[:8]:10s} {r['property_type'] or '':6s} "
                   f"{year:>6s} {stock:>5s}")


@cli.command()
@click.option("--output", "-o", type=click.Path(), default=None, help="输出CSV路径")
def export(output):
    """导出全部小区数据到CSV"""
    conn = get_conn()
    rows = conn.execute(
        "SELECT name, district, subdistrict, property_type, listing_count, "
        "build_year, address, crawled_at FROM communities ORDER BY district, name"
    ).fetchall()
    conn.close()

    path = Path(output) if output else DATA_DIR / "communities_full.csv"
    df = pd.DataFrame([dict(r) for r in rows])
    df.to_csv(path, index=False, encoding="utf-8-sig")
    click.echo(f"已导出 {len(df)} 条记录到 {path}")


@cli.command()
def districts():
    """列出深圳各区及商圈分布"""
    conn = get_conn()
    rows = conn.execute(
        "SELECT district, subdistrict, COUNT(*) as cnt FROM communities "
        "WHERE subdistrict != '' AND subdistrict IS NOT NULL "
        "GROUP BY district, subdistrict ORDER BY district, cnt DESC"
    ).fetchall()
    conn.close()

    current_district = ""
    for r in rows:
        if r["district"] != current_district:
            current_district = r["district"]
            click.echo(f"\n{current_district}:")
        click.echo(f"  {r['subdistrict']:10s} ({r['cnt']}个小区)")
