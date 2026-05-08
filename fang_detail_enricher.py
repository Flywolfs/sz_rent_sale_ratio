#!/usr/bin/env python3
"""房天下深圳住宅小区详情补全

用法:
  python fang_detail_enricher.py 福田 "cookie"     # 只跑福田
  python fang_detail_enricher.py 南山 "cookie"     # 只跑南山
  python fang_detail_enricher.py export           # 导出全部
"""

import httpx, re, sqlite3, time, sys, csv
from pathlib import Path

DB = Path(__file__).parent / "data" / "sz_house.db"

# 各区配置: {区名: (district_id, {商圈名: subdistrict_id})}
DISTRICTS = {
    "福田": (85, {
        "华强": 318, "梅林": 325, "景田": 323, "皇岗": 320, "莲花": 319,
        "福田中心区": 322, "上步": 317, "车公庙": 326, "石厦": 2084,
        "香蜜湖": 324, "新洲": 321, "八卦岭": 316, "上下沙": 327,
        "农科中心": 2086, "保税区": 2085, "竹子林": 4647, "笔架山": 2083,
    }),
    "南山": (87, {
        "华侨城": 339, "后海": 345, "科技园": 340, "南头": 342,
        "南山中心区": 4800, "南油": 343, "前海": 344, "蛇口": 346, "西丽": 341,
    }),
    "罗湖": (86, {
        "布心": 331, "宝安南": 337, "翠竹": 332, "蔡屋围": 336,
        "东门": 335, "黄贝岭": 329, "洪湖": 4648, "莲塘": 328,
        "泥岗": 2082, "人民南": 334, "水库": 330, "笋岗": 333, "银湖": 338,
    }),
    "龙华区": (13080, {
        "坂田": 351, "大浪": 14334, "观澜": 2094, "龙华": 350, "民治": 14333,
    }),
}


def extract_detail(html):
    bld = unit = pm = None
    for pat in [r'<(?:span|div)[^>]*>(?:楼栋总数|楼栋|栋数)</(?:span|div)>\s*<(?:p|span)[^>]*>(\d+)栋',
                 r'楼栋总数[：:]\s*(\d+)']:
        m = re.search(pat, html); 
        if m: bld = int(m.group(1)); break
    for pat in [r'<(?:span|div)[^>]*>(?:房屋总数|总户数|户数)</(?:span|div)>\s*<(?:p|span)[^>]*>(\d+)户',
                 r'(?:房屋总数|总户数)[：:]\s*(\d+)户']:
        m = re.search(pat, html)
        if m: unit = int(m.group(1)); break
    for pat in [r'<(?:span|div)[^>]*>物业公司</(?:span|div)>\s*<(?:p|span)[^>]*>(?:<a[^>]*>)?([^<]{2,40})(?:</a>)?',
                 r'物业公司[：:]\s*([^<\n]{2,40})']:
        m = re.search(pat, html)
        if m: pm = m.group(1).strip(); break
    return bld, unit, pm


COLUMNS = ['小区名称','区域','商圈','类型','在售套数','建成年份','fang_id','楼栋总数','房屋总数','物业公司','地址','已爬详情']
COLS_SQL = "name,district,subdistrict,property_type,listing_count,build_year,fang_id,building_count,unit_count,property_company,address,detail_crawled"

def export_csv():
    conn = sqlite3.connect(str(DB))
    data_dir = Path(__file__).parent / "data"

    districts = conn.execute("SELECT DISTINCT district FROM communities WHERE property_type='住宅' ORDER BY district").fetchall()
    grand_total = 0

    for (dist,) in districts:
        rows = conn.execute(f"SELECT {COLS_SQL} FROM communities WHERE property_type='住宅' AND district=? ORDER BY subdistrict,name", (dist,)).fetchall()
        if not rows:
            continue
        safe_name = dist.replace("/", "_")
        out = data_dir / f"{safe_name}_小区详情_含物业楼栋.csv"
        with open(out,'w',newline='',encoding='utf-8-sig') as f:
            w = csv.writer(f)
            w.writerow(COLUMNS)
            for r in rows:
                w.writerow(r)
        total = len(rows)
        fid = sum(1 for r in rows if r[6])
        det = sum(1 for r in rows if r[7] or r[8] or r[9])
        print(f"  {dist:4s}: {total:4d} 小区 | fang_id={fid:4d} | 有详情={det:4d} | {out.name}")
        grand_total += total

    print(f"\n总计: {grand_total} 条住宅数据")
    conn.close()


def get_total_pages(html, dist_id, sd_id):
    nums = re.findall(rf'/housing/{dist_id}_{sd_id}_1_3_0_0_(\d+)_0_0_0/', html)
    if nums: return max(int(n) for n in nums)
    m = re.search(r'共\s*(\d+)\s*页', html)
    return int(m.group(1)) if m else 1


def crawl(conn, client, district_name):
    dist_id, subdistricts = DISTRICTS[district_name]
    if not subdistricts:
        print(f"错误: {district_name} 的商圈ID未配置，请在脚本中填入")
        return

    # Phase 1: 补全 fang_id
    before = conn.execute(f"SELECT COUNT(*) FROM communities WHERE district='{district_name}' AND fang_id IS NOT NULL").fetchone()[0]
    print(f"Phase 1: {district_name} fang_id (当前 {before})")

    total_fid = 0
    for sd_name, sd_id in subdistricts.items():
        existing = conn.execute("SELECT COUNT(*) FROM communities WHERE district=? AND subdistrict=?", (district_name, sd_name)).fetchone()[0]
        missing_fid = conn.execute("SELECT COUNT(*) FROM communities WHERE district=? AND subdistrict=? AND fang_id IS NULL", (district_name, sd_name)).fetchone()[0]
        if existing > 0 and missing_fid == 0:
            continue
        need = max(missing_fid, 1)  # at least crawl once to discover new communities

        url = f"https://sz.esf.fang.com/housing/{dist_id}_{sd_id}_1_3_0_0_1_0_0_0/"
        resp = client.get(url)
        total_pages = get_total_pages(resp.text, dist_id, sd_id)
        print(f"  {sd_name}: 缺{need}个, {total_pages}页")

        sd_new = 0
        for page in range(1, total_pages + 1):
            if page > 1:
                resp = client.get(f"https://sz.esf.fang.com/housing/{dist_id}_{sd_id}_1_3_0_0_{page}_0_0_0/")

            blocks = re.findall(r'<dl class="plotListwrap clearfix">(.*?)</dl>', resp.text, re.DOTALL)
            if not blocks:
                break

            for block in blocks:
                m = re.search(r'<a[^>]*href="/loupan/(\d+)\.htm"[^>]*class="plotTit"[^>]*>([^<]+)</a>', block)
                if not m:
                    continue
                fid, name = m.group(1), m.group(2).strip()

                lc_m = re.search(r'<a[^>]*href="/loupan/\d+/chushou/"[^>]*>\s*(\d+)\s*</a>', block)
                listing_count = int(lc_m.group(1)) if lc_m else None

                by_m = re.search(r'<li>\s*(\d{4})年建成</li>', block)
                build_year = int(by_m.group(1)) if by_m else None

                # address: text after district/subdistrict links in second <p>
                addr_m = re.search(r'<a[^>]*>[^<]+</a>-<a[^>]*>[^<]+</a>\s*([^<]+)</p>', block)
                address = addr_m.group(1).strip() if addr_m else None

                tc = conn.total_changes
                conn.execute("INSERT OR IGNORE INTO communities (name,district,subdistrict,property_type,listing_count,build_year,address,fang_id) VALUES (?,?,?,'住宅',?,?,?,?)",
                             (name, district_name, sd_name, listing_count, build_year, address, fid))
                conn.execute("UPDATE communities SET fang_id=COALESCE(fang_id,?), listing_count=COALESCE(listing_count,?), build_year=COALESCE(build_year,?), address=COALESCE(address,?) WHERE district=? AND subdistrict=? AND name=?",
                             (fid, listing_count, build_year, address, district_name, sd_name, name))
                if conn.total_changes > tc:
                    sd_new += 1
            conn.commit()

        total_fid += sd_new
        print(f"    +{sd_new} 条")

    after_fid = conn.execute(f"SELECT COUNT(*) FROM communities WHERE district='{district_name}' AND fang_id IS NOT NULL").fetchone()[0]
    print(f"Phase 1 完成: fang_id={after_fid} (+{after_fid-before})\n")

    # Phase 2: 补全详情
    before_det = conn.execute(f"SELECT COUNT(*) FROM communities WHERE district='{district_name}' AND building_count IS NOT NULL").fetchone()[0]
    print(f"Phase 2: 补全详情 (当前 {before_det})")

    todo = conn.execute(f"SELECT name, fang_id FROM communities WHERE district='{district_name}' AND fang_id IS NOT NULL AND detail_crawled=0 AND (building_count IS NULL OR unit_count IS NULL OR property_company IS NULL OR listing_count IS NULL OR build_year IS NULL OR address IS NULL) ORDER BY subdistrict, name").fetchall()
    print(f"  待处理: {len(todo)} 个\n")

    detail_ok = detail_nodata = detail_fail = 0
    for name, fid in todo:
        try:
            detail = client.get(f"https://sz.esf.fang.com/loupan/{fid}.htm")
            bld, unit, pm = extract_detail(detail.text)

            # fallback: listing_count, build_year & address from detail page
            lc_m = re.search(r'二手房源[^\d]*?(\d+)套', detail.text)
            lc = int(lc_m.group(1)) if lc_m else None
            by_m = re.search(r'建筑年代[^\d]*?(\d{4})年建成', detail.text)
            by = int(by_m.group(1)) if by_m else None
            addr_m = re.search(r'<p class="info_add">\s*<span>([^<]+)</span>', detail.text)
            addr = addr_m.group(1).strip() if addr_m else None

            if bld or unit or pm or lc or by or addr:
                conn.execute("UPDATE communities SET building_count=?,unit_count=?,property_company=?,listing_count=COALESCE(listing_count,?),build_year=COALESCE(build_year,?),address=COALESCE(address,?),detail_crawled=1 WHERE fang_id=? AND name=?",
                             (bld, unit, pm, lc, by, addr, fid, name))
                conn.commit(); detail_ok += 1
                print(f"  ✓ {name[:22]:22s} 楼={bld or '-'} 户={unit or '-'} 物业={pm or '-'} 售={lc or '-'} 年={by or '-'} 址={addr or '-'}")
            else:
                conn.execute("UPDATE communities SET detail_crawled=1 WHERE fang_id=? AND name=?", (fid, name))
                conn.commit(); detail_nodata += 1
                print(f"  - {name[:24]:24s} 无数据")
            time.sleep(0.15)
        except Exception as e:
            detail_fail += 1
            print(f"  ✗ {name[:25]:25s} {e}")

    after_det = conn.execute(f"SELECT COUNT(*) FROM communities WHERE district='{district_name}' AND building_count IS NOT NULL").fetchone()[0]
    after_lc = conn.execute(f"SELECT COUNT(*) FROM communities WHERE district='{district_name}' AND listing_count IS NOT NULL").fetchone()[0]
    after_by = conn.execute(f"SELECT COUNT(*) FROM communities WHERE district='{district_name}' AND build_year IS NOT NULL").fetchone()[0]
    print()
    print(f"Phase 2: ok={detail_ok} nodata={detail_nodata} fail={detail_fail}")
    print(f"  楼栋数: {before_det}→{after_det}  在售套数: {after_lc}  建成年份: {after_by}")


def main():
    if len(sys.argv) < 2:
        print("用法: python fang_detail_enricher.py <区名> <cookie>")
        print("      python fang_detail_enricher.py export")
        print(f"可用区: {list(DISTRICTS.keys())}")
        return

    if sys.argv[1] == "export":
        export_csv(); return

    district = sys.argv[1]
    if district not in DISTRICTS:
        print(f"未知区: {district}, 可用: {list(DISTRICTS.keys())}")
        return

    cookie = sys.argv[2] if len(sys.argv) > 2 else input("粘贴 cookie: ").strip()
    if not cookie: print("无 cookie"); return

    headers = {"User-Agent": "Mozilla/5.0", "Accept-Language": "zh-CN", "Cookie": cookie, "Referer": "https://sz.esf.fang.com/housing/"}
    conn = sqlite3.connect(str(DB), timeout=30)
    client = httpx.Client(headers=headers, timeout=15, follow_redirects=True)
    try: crawl(conn, client, district)
    finally: conn.close(); client.close()


if __name__ == "__main__":
    main()
