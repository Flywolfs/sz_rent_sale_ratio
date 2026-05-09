"""行舟深房微信小程序自动化 — 完整版

流程:
  首页 → 点击搜索框 → 跳转搜索页 → 输入小区名 → 点击结果 → 
  小区详情页 → 点击「历史成交」→ 滚动截取成交列表 → 
  切换「租赁成交」→ 滚动截取租赁列表 → 
  按相似面积+近期匹配 → 计算租售比

用法:
  python miniprogram_auto.py auto --csv data/福田_2000年后住宅_在售.csv
  python miniprogram_auto.py manual --csv data/福田_2000年后住宅_在售.csv
"""

import csv
import json
import os
import re
import subprocess
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

# ============================================================
# 坐标加载
# ============================================================

_CALIB_FILE = Path(__file__).parent.parent.parent / "coords_calibrated.json"
_RESOLUTION = {"width": 1080, "height": 1920}
_COORDS_RAW = {}

if _CALIB_FILE.exists():
    try:
        _data = json.loads(_CALIB_FILE.read_text())
        _RESOLUTION = _data.get("resolution", _RESOLUTION)
        for k, v in _data.get("points", {}).items():
            _COORDS_RAW[k] = (v["x_ratio"], v["y_ratio"])
        print(f"已加载校准坐标 ({_RESOLUTION['width']}x{_RESOLUTION['height']})")
    except Exception:
        pass

EMULATOR_WIDTH = _RESOLUTION["width"]
EMULATOR_HEIGHT = _RESOLUTION["height"]

_DEFAULTS = {
    # 首页
    "home_search_box":       (0.5, 0.08),
    # 搜索页
    "search_input_field":    (0.5, 0.12),
    "search_first_result":   (0.5, 0.26),
    # 小区统计信息页
    "stats_sale_btn":        (0.5, 0.45),   # 「历史成交记录」按钮
    # 成交详情页
    "detail_tab_rental":     (0.75, 0.10),  # 「租赁成交」tab
    # 手势
    "back_swipe_start":      (0.02, 0.50),
    "back_swipe_end":        (0.30, 0.50),
    "scroll_mid_top":        (0.50, 0.55),
    "scroll_mid_end":        (0.50, 0.25),
}
COORDS = {**_DEFAULTS, **_COORDS_RAW}


def ratio_to_pixel(xr: float, yr: float) -> tuple[int, int]:
    return (int(xr * EMULATOR_WIDTH), int(yr * EMULATOR_HEIGHT))


# ============================================================
# 触摸注入 — 多后端自动降级: sendevent > uiautomator2 > adb input
# ============================================================

import uiautomator2 as u2

_touch_backend = None  # "sendevent" | "u2" | "adb"
_device = None
DEBUG = os.environ.get("DEBUG_ADB") == "1"

def _init_touch_backend():
    """检测可用的触摸后端，优先级: adb input > uiautomator2 > sendevent"""
    global _touch_backend
    if _touch_backend:
        return

    # 1. 尝试 adb input（用户已开启 USB 调试安全设置）
    try:
        subprocess.run("adb shell input tap 100 100", shell=True, capture_output=True, timeout=5)
        _touch_backend = "adb"
        print(f"  ✓ 触摸后端: adb input")
        return
    except Exception:
        pass

    # 2. 尝试 uiautomator2
    try:
        d = u2.connect()
        d.info
        _device = d
        _touch_backend = "u2"
        print(f"  ✓ 触摸后端: uiautomator2 ({d.info.get('productName', '?')})")
        return
    except Exception:
        pass

    # 3. 回退 sendevent
    try:
        from .sendevent_touch import tap as se_tap, swipe as se_swipe, TOUCH_DEV
        subprocess.run(f"adb shell sendevent {TOUCH_DEV} 0 0 0", shell=True,
                       capture_output=True, timeout=3)
        _touch_backend = "sendevent"
        print(f"  ✓ 触摸后端: sendevent ({TOUCH_DEV})")
        return
    except Exception:
        pass

    _touch_backend = None
    print(f"  ✗ 无可用触摸后端! 只能用手动模式")


def _touch_tap(x: int, y: int):
    """执行点击，自动选择可用后端"""
    if _touch_backend == "sendevent":
        from .sendevent_touch import tap as se_tap
        se_tap(x, y)
    elif _touch_backend == "u2":
        _device.click(x, y)
    else:
        subprocess.run(f"adb shell input tap {x} {y}", shell=True, capture_output=True)


def _touch_swipe(x1: int, y1: int, x2: int, y2: int, duration_ms: int = 300):
    """执行滑动"""
    if _touch_backend == "sendevent":
        from .sendevent_touch import swipe as se_swipe
        se_swipe(x1, y1, x2, y2, duration_ms=duration_ms)
    elif _touch_backend == "u2":
        _device.swipe(x1, y1, x2, y2, duration=duration_ms / 1000.0)
    else:
        subprocess.run(f"adb shell input swipe {x1} {y1} {x2} {y2} {duration_ms}",
                       shell=True, capture_output=True)


def _touch_type(text: str):
    """输入文字 — u2 fastinput 优先（已验证可用），ADBKeyboard 备用"""
    if DEBUG:
        print(f"    [TYPE] '{text}'")

    # 方案1: uiautomator2 fastinput（第一次小区用的就是这个）
    try:
        global _device
        if _device is None:
            _device = u2.connect()
        _device.set_fastinput_ime(True)
        time.sleep(0.2)
        _device.send_keys(text, clear=True)
        time.sleep(0.2)
        # 注意: 不调用 set_fastinput_ime(False)，避免切回原输入法时崩溃
        if DEBUG:
            print(f"    [TYPE] u2 fastinput 完成")
        return
    except Exception as e:
        if DEBUG:
            print(f"    [TYPE] u2 fastinput 失败: {e}")

    # 方案2: ADBKeyboard
    try:
        subprocess.run(
            "adb shell ime set com.android.adbkeyboard/.AdbIME",
            shell=True, capture_output=True, timeout=3
        )
        time.sleep(0.2)
        escaped = text.replace(" ", "%s")
        subprocess.run(
            f'adb shell am broadcast -a ADB_INPUT_TEXT --es msg "{escaped}"',
            shell=True, capture_output=True, timeout=5
        )
        if DEBUG:
            print(f"    [TYPE] ADBKeyboard 完成")
        return
    except Exception as e:
        if DEBUG:
            print(f"    [TYPE] ADBKeyboard 失败: {e}")

    # 方案3: 剪贴板
    try:
        escaped = text.replace("'", "\\'")
        subprocess.run("adb shell cmd clipboard set ''", shell=True, capture_output=True)
        time.sleep(0.1)
        subprocess.run(f"adb shell cmd clipboard set '{escaped}'", shell=True, capture_output=True)
        time.sleep(0.15)
        subprocess.run("adb shell input keyevent 279", shell=True, capture_output=True)
        if DEBUG:
            print(f"    [TYPE] 剪贴板粘贴完成")
    except Exception as e:
        print(f"    [TYPE] 全部方案失败: {e}")


def touch_screenshot(path: str):
    """截图（始终用 adb screencap — 最快）"""
    subprocess.run("adb shell screencap -p /sdcard/auto_screen.png", shell=True, capture_output=True)
    subprocess.run(f"adb pull /sdcard/auto_screen.png {path}", shell=True, capture_output=True)
    if DEBUG:
        size = os.path.getsize(path) if os.path.exists(path) else 0
        print(f"    [SCREENSHOT] {path} ({size} bytes)")


def touch_check_device() -> bool:
    try:
        out = subprocess.run("adb devices", shell=True, capture_output=True, text=True).stdout
        return any("\tdevice" in l for l in out.split("\n"))
    except:
        return False


# ---- 供 Bot 调用的比例坐标封装 ----

def _tap(xr: float, yr: float):
    """Bot 用比例坐标点击"""
    x, y = ratio_to_pixel(xr, yr)
    if DEBUG:
        print(f"    [TAP] ({xr:.3f},{yr:.3f}) → ({x},{y})")
    _init_touch_backend()
    _touch_tap(x, y)


def _type(text: str):
    """Bot 用输入文本"""
    if DEBUG:
        print(f"    [TYPE] '{text}'")
    _init_touch_backend()
    _touch_type(text)


def _scroll_up(n: int = 1):
    """Bot 用向上滚动"""
    sx, sy = ratio_to_pixel(*COORDS["scroll_mid_top"])
    ex, ey = ratio_to_pixel(*COORDS["scroll_mid_end"])
    _init_touch_backend()
    for _ in range(n):
        if DEBUG:
            print(f"    [SCROLL] ({sx},{sy}) → ({ex},{ey})")
        _touch_swipe(sx, sy, ex, ey, 600)
        time.sleep(0.25)


def _swipe_back():
    """Bot 用返回手势"""
    sx, sy = ratio_to_pixel(*COORDS["back_swipe_start"])
    ex, ey = ratio_to_pixel(*COORDS["back_swipe_end"])
    _init_touch_backend()
    if DEBUG:
        print(f"    [BACK] ({sx},{sy}) → ({ex},{ey})")
    _touch_swipe(sx, sy, ex, ey, 400)


def _screenshot(path: str):
    touch_screenshot(path)


# ============================================================
# OCR 识别
# ============================================================

_ocr_instance = None

def get_ocr():
    global _ocr_instance
    if _ocr_instance is None:
        # RapidOCR (Paddle) — 用户首选，速度快效果好
        try:
            from rapidocr_paddle import RapidOCR
            print("    正在加载 RapidOCR (Paddle)...")
            _ocr_instance = RapidOCR(det_use_cuda=True, cls_use_cuda=True, rec_use_cuda=True)
            print("    RapidOCR 就绪 (Paddle)")
            return _ocr_instance
        except ImportError:
            pass
        # 兜底 RapidOCR (ONNX)
        try:
            _base = os.path.join(os.path.dirname(__file__), "..", "..", ".venv", "lib", "python3.12", "site-packages", "nvidia")
            _cu_paths = [
                os.path.join(_base, "cu13", "lib"),
                os.path.join(_base, "cublas", "lib"),
                os.path.join(_base, "cudnn", "lib"),
                os.path.join(_base, "cufft", "lib"),
                os.path.join(_base, "cusolver", "lib"),
                os.path.join(_base, "cusparse", "lib"),
            ]
            for _p in _cu_paths:
                _p = os.path.abspath(_p)
                if os.path.isdir(_p):
                    os.environ.setdefault("LD_LIBRARY_PATH", "")
                    if _p not in os.environ["LD_LIBRARY_PATH"]:
                        os.environ["LD_LIBRARY_PATH"] = _p + ":" + os.environ["LD_LIBRARY_PATH"]
            from rapidocr_onnxruntime import RapidOCR
            print("    正在加载 RapidOCR (ONNX)...")
            _ocr_instance = RapidOCR()
            print("    RapidOCR 就绪 (ONNX)")
            return _ocr_instance
        except ImportError:
            _ocr_instance = "tesseract"
            print("    OCR: tesseract 模式")
    return _ocr_instance


def ocr_text(image_path: str) -> str:
    ocr = get_ocr()
    if ocr == "tesseract":
        import pytesseract
        from PIL import Image
        return pytesseract.image_to_string(Image.open(image_path), lang="chi_sim+eng")

    print(f"    OCR 识别中...")
    import time as _time
    start = _time.time()

    if type(ocr).__name__ == "RapidOCR":
        results, _ = ocr(image_path)
        texts = [r[1] for r in results] if results else []
    else:
        # EasyOCR
        results = ocr.readtext(image_path)
        texts = [r[1] for r in results]

    elapsed = _time.time() - start
    print(f"    OCR 完成 ({elapsed:.1f}s, {len(texts)} 段文字)")
    return "\n".join(texts)


def ocr_parse_transactions(image_path: str, mode: str = "sale") -> list[dict]:
    """从小程序成交/租赁截图中解析记录
    
    成交: ...成交价 xxx万 成交单价 xx万/m² 成交日期 xx 数据来源：网络x
    租赁: 小区名x室xxm² xx元/月 ... 日期 (无数据来源尾缀)
    """
    text = ocr_text(image_path)
    preview = text.replace('\n', ' | ')
    print(f"    OCR原文({mode}): {preview[:300]}")

    if "暂无历史成交记录" in text or "暂无租赁成交记录" in text:
        print(f"    → 页面显示暂无记录，跳过")
        return []

    records = []
    
    if mode == "rental":
        # 租赁：按「数字室xxm²」前瞻分割（非贪婪）
        segments = re.split(r"(?=\S+?\d室\d{2,3}\s*(?:m²|㎡|m2))", text)
    else:
        # 成交：按「数据来源」分割
        segments = re.split(r"数据来源[：:]\s*网络\S*", text)
    
    for seg in segments:
        seg = seg.strip()
        if not seg or len(seg) < 10:
            continue
        
        # 记录开头必须有: x室xx㎡
        if not re.search(r"\d室.*\d{2,4}\s*(?:m²|㎡|m2|平米)", seg):
            continue
        
        record = {}
        
        # 日期
        date_m = re.search(r"(\d{4}[-./]\d{1,2}[-./]\d{1,2})", seg)
        if date_m:
            record["date"] = date_m.group(1)
        
        # 面积
        area_m = re.search(r"(\d{2,4}(?:\.\d)?)\s*(?:m²|㎡|m2|平米)", seg)
        if area_m:
            record["area"] = float(area_m.group(1))
        
        # 户型
        layout_m = re.search(r"(\d室\d厅(?:\d卫)?)", seg)
        if layout_m:
            record["layout"] = layout_m.group(1)
        
        if mode == "rental":
            # 月租金: 3900元/月
            rent_m = re.search(r"(?<!\d\.\d)(\d{4,6})\s*元/月(?!\s*㎡)", seg)
            if rent_m:
                record["monthly_rent"] = float(rent_m.group(1))
                # 如果有面积，也算每平米租金
                if "area" in record:
                    record["rent_per_sqm"] = float(rent_m.group(1)) / record["area"]
            # 提取每平米租金: 118.2元/m²/月
            per_sqm_m = re.search(r"(\d+\.?\d*)\s*元/(?:m²|㎡|m2)/月", seg)
            if per_sqm_m:
                val = float(per_sqm_m.group(1))
                record["rent_per_sqm"] = val
                if "monthly_rent" not in record and "area" in record:
                    record["monthly_rent"] = val * record["area"]
            # 兜底: 4500元/日 → x30
            daily_m = re.search(r"(\d{3,6})\s*元/日", seg)
            if daily_m and "monthly_rent" not in record:
                record["monthly_rent"] = float(daily_m.group(1)) * 30
        else:
            # 成交单价
            up_m = re.search(r"(\d+\.?\d*)\s*万/(?:m²|㎡|m2)", seg)
            if up_m:
                record["unit_price"] = float(up_m.group(1)) * 10000
            else:
                up_m = re.search(r"(\d{3,6}(?:,\d{3})*)\s*元/(?:㎡|m²|m2)", seg)
                if up_m:
                    record["unit_price"] = float(up_m.group(1).replace(",", ""))
            
            # 总价
            tp_m = re.search(r"成交价[：:]\s*(\d+)\s*万", seg)
            if not tp_m:
                tp_m = re.search(r"(?<!\d)(\d{3,5})\s*万", seg)
            if tp_m:
                record["total_price"] = float(tp_m.group(1))
        
        if "area" in record:
            records.append(record)

    return records


# ============================================================
# 数据匹配与计算
# ============================================================

def parse_date(d: str) -> Optional[datetime]:
    """解析各种日期格式"""
    for fmt in ["%Y-%m-%d", "%Y-%m", "%Y.%m", "%Y年%m月", "%Y.%m.%d", "%Y年%m月%d日"]:
        try:
            return datetime.strptime(d.replace("年", "-").replace("月", "").replace(".", "-"), fmt.replace("年", "-").replace("月", ""))
        except:
            continue
    # 尝试只解析年月
    try:
        m = re.match(r"(\d{4})[-./](\d{1,2})", d)
        if m:
            return datetime(int(m.group(1)), int(m.group(2)), 1)
    except:
        pass
    return None


def _calc_community_ratio(sale_records, rental_records):
    """计算小区级别平均租售比：均价 = avg(sale_unit_price), 每平米月租 = avg(rent_per_sqm)"""
    sale_prices = [r["unit_price"] for r in sale_records if r.get("unit_price")]
    rent_per_sqms = [r["rent_per_sqm"] for r in rental_records if r.get("rent_per_sqm")]

    if not sale_prices or not rent_per_sqms:
        return None, None

    avg_sale = sum(sale_prices) / len(sale_prices)
    avg_rent = sum(rent_per_sqms) / len(rent_per_sqms)
    ratio = avg_sale / (avg_rent * 12) if avg_rent > 0 else 0
    yield_pct = (avg_rent * 12 / avg_sale * 100) if avg_sale > 0 else 0

    community = {
        "成交记录数": len(sale_prices),
        "租赁记录数": len(rent_per_sqms),
        "均价(元/㎡)": int(avg_sale),
        "每平米月租(元)": round(avg_rent, 2),
        "年化租金(元/㎡)": round(avg_rent * 12, 2),
        "租售比(年)": round(ratio, 1),
        "租金收益率(%)": round(yield_pct, 2),
    }

    # ---- 按户型（卧室数）分组计算（成交记录无户型，通过租赁面积映射）----
    from collections import defaultdict

    # 从租赁记录构建: 卧室数 → 面积集合
    bed_areas = defaultdict(set)
    for r in rental_records:
        if r.get("layout") and r.get("area"):
            beds = _extract_bedrooms(r["layout"])
            if beds:
                bed_areas[beds].add(float(r["area"]))

    # 按面积将成交记录归入户型组（精确匹配 + 8% 容忍度）
    sale_by_bed = defaultdict(list)
    TOL = 0.08
    for r in sale_records:
        if not r.get("unit_price") or not r.get("area"):
            continue
        sa = float(r["area"])
        matched = False
        for beds, areas in bed_areas.items():
            if sa in areas:
                sale_by_bed[beds].append(r["unit_price"])
                matched = True
                break
        if matched:
            continue
        for beds, areas in bed_areas.items():
            for ref_area in areas:
                if ref_area > 0 and abs(sa - ref_area) / ref_area <= TOL:
                    sale_by_bed[beds].append(r["unit_price"])
                    matched = True
                    break
            if matched:
                break

    # 租赁记录按卧室数分组
    rent_by_bed = defaultdict(list)
    for r in rental_records:
        if r.get("rent_per_sqm") and r.get("layout"):
            beds = _extract_bedrooms(r["layout"])
            if beds:
                rent_by_bed[beds].append(r["rent_per_sqm"])

    layout_results = {}
    for beds in sorted(set(list(sale_by_bed.keys()) + list(rent_by_bed.keys()))):
        s_prices = sale_by_bed.get(beds, [])
        r_prices = rent_by_bed.get(beds, [])
        if len(s_prices) < 2 or len(r_prices) < 2:
            continue
        avg_s = sum(s_prices) / len(s_prices)
        avg_r = sum(r_prices) / len(r_prices)
        r = avg_s / (avg_r * 12) if avg_r > 0 else 0
        y = (avg_r * 12 / avg_s * 100) if avg_s > 0 else 0
        layout_results[f"{beds}室"] = {
            "成交记录数": len(s_prices),
            "租赁记录数": len(r_prices),
            "均价(元/㎡)": int(avg_s),
            "每平米月租(元)": round(avg_r, 2),
            "租售比(年)": round(r, 1),
            "租金收益率(%)": round(y, 2),
        }

    return community, layout_results


def _extract_bedrooms(layout: str):
    """从户型字符串提取卧室数：'3室2厅1卫' -> 3"""
    import re
    m = re.match(r'(\d+)室', layout)
    return int(m.group(1)) if m else None


def match_and_calculate(
    sale_records: list[dict],
    rental_records: list[dict],
    months: int = 3,
    area_tolerance: float = 0.08,
) -> list[dict]:
    """按户型维度匹配成交和租赁记录，计算每组租售比。

    核心思路：成交记录不含户型（X室），租赁记录含户型。
    用租赁记录中 X室→面积 的映射，将成交记录按面积归入对应户型组。

    匹配策略：
      1. 精确面积匹配：sale.area == rental.area 直接归入该户型
      2. 8% 容忍度匹配：未匹配的 sale 面积在已匹配户型面积的 ±8% 内也归入

    Returns:
        [{"户型": "2室", ...}, ...]
    """
    from collections import defaultdict

    cutoff = datetime.now() - timedelta(days=months * 30)

    def filter_recent(records):
        result = []
        for r in records:
            if "area" not in r:
                continue
            d = parse_date(r.get("date", ""))
            if d and d >= cutoff:
                r["_parsed_date"] = d
                result.append(r)
        return result

    recent_sales = filter_recent(sale_records)
    recent_rentals = filter_recent(rental_records)

    if not recent_sales or not recent_rentals:
        return []

    # --- 从租赁记录构建: 户型(卧室数) → 面积集合 ---
    bed_areas = defaultdict(set)  # {1: {45.0, 50.0}, 2: {65.0, 72.0}, ...}
    for r in recent_rentals:
        if r.get("layout"):
            beds = _extract_bedrooms(r["layout"])
            if beds and r.get("area"):
                bed_areas[beds].add(float(r["area"]))

    if not bed_areas:
        return []

    # --- 按面积将成交记录归入户型组 ---
    sale_groups = defaultdict(list)  # {1: [sale1, sale2], 2: [...]}

    for r in recent_sales:
        if not r.get("unit_price") or not r.get("area"):
            continue
        sa = float(r["area"])

        # Step 1: 精确面积匹配
        matched = False
        for beds, areas in bed_areas.items():
            if sa in areas:
                sale_groups[beds].append(r)
                matched = True
                break
        if matched:
            continue

        # Step 2: ±8% 容忍度匹配
        for beds, areas in bed_areas.items():
            for ref_area in areas:
                if ref_area > 0 and abs(sa - ref_area) / ref_area <= area_tolerance:
                    sale_groups[beds].append(r)
                    matched = True
                    break
            if matched:
                break

    # --- 租赁记录按卧室数分组 ---
    rental_groups = defaultdict(list)
    for r in recent_rentals:
        if r.get("rent_per_sqm") and r.get("layout"):
            beds = _extract_bedrooms(r["layout"])
            if beds:
                rental_groups[beds].append(r)

    all_beds = sorted(set(list(sale_groups.keys()) + list(rental_groups.keys())))
    results = []

    for beds in all_beds:
        sales = sale_groups.get(beds, [])
        rentals = rental_groups.get(beds, [])
        if not sales or not rentals:
            continue

        avg_sale = sum(r["unit_price"] for r in sales) / len(sales)
        avg_rent = sum(r["rent_per_sqm"] for r in rentals) / len(rentals)
        annual_rent = avg_rent * 12
        ratio = avg_sale / annual_rent if annual_rent > 0 else 0
        yield_pct = (annual_rent / avg_sale * 100) if avg_sale > 0 else 0

        sale_dates = sorted([r.get("date","") for r in sales if r.get("date")])
        rental_dates = sorted([r.get("date","") for r in rentals if r.get("date")])

        results.append({
            "户型": f"{beds}室",
            "成交记录数": len(sales),
            "租赁记录数": len(rentals),
            "成交日期范围": f"{sale_dates[0]}~{sale_dates[-1]}" if sale_dates else "",
            "租赁日期范围": f"{rental_dates[0]}~{rental_dates[-1]}" if rental_dates else "",
            "均价(元/㎡)": int(avg_sale),
            "每平米月租(元)": round(avg_rent, 2),
            "租售比(年)": round(ratio, 1),
            "租金收益率(%)": round(yield_pct, 2),
        })

    return results


# ---- 统计信息页解析 ----


def parse_stats_page(ocr_text):
    """从小程序小区统计信息页 OCR 文本中提取统计数量。

    小程序 OCR 横向排列: ['统计在售数量','近3月统计成交','历史统计成交','24套','1套','131套']
    通过位置对应: 第一个数字 = 统计在售数量, 第三个数字 = 历史统计成交
    """
    import re
    result = {}
    numbers = re.findall(r'(\d+)\s*套', ocr_text)
    if len(numbers) >= 1:
        result["统计在售数量"] = int(numbers[0])
    if len(numbers) >= 3:
        result["历史统计成交"] = int(numbers[2])
    return result


# ---- 智能滚动（按日期截止）----


_CUTOFF = None
_OCR_LOG = []  # 累积各小区 OCR 原文记录


def set_scroll_cutoff(months=None, cutoff_date=None):
    """设置滚动截止日期。months 和 cutoff_date 二选一。"""
    global _CUTOFF
    if cutoff_date:
        d = parse_date(cutoff_date)
        _CUTOFF = d if d else (datetime.now() - timedelta(days=months * 30 if months else 90))
    else:
        _CUTOFF = datetime.now() - timedelta(days=(months or 3) * 30)


def _accumulate_ocr_log(name: str, record_type: str, screens: list):
    """累积 OCR 原文记录到全局日志"""
    import os as _os
    pages = []
    for s in screens:
        pages.append({
            "page_name": _os.path.basename(s["file"]),
            "ocr_result": s.get("ocr_text", ""),
        })
    entry = {"house_name": name, "records": {record_type: pages}}
    _OCR_LOG.append(entry)


def _flush_ocr_log(out_dir):
    """写入 OCR 原文 JSON 文件"""
    log_path = out_dir / "ocr_raw_log.json"
    with open(str(log_path), "w", encoding="utf-8") as f:
        json.dump(_OCR_LOG, f, ensure_ascii=False, indent=2)
    print(f"OCR \u539f\u6587\u65e5\u5fd7 \u2192 {log_path}")


# ============================================================
# 自动化流程
# ============================================================

class MiniProgramBot:
    """行舟深房自动化机器人"""

    def __init__(self, mode: str = "auto"):
        self.mode = mode
        self.ss_dir = Path("data/screenshots")
        self.ss_dir.mkdir(parents=True, exist_ok=True)

    # --- 步骤1: 点击搜索框 ---
    def step_click_search(self, name: str):
        """首页 → 点击搜索框 → 跳转到搜索页"""
        print(f"  [1/8] 点击搜索框...")
        if self.mode == "auto":
            # 截图验证：点击前
            ss_before = str(self.ss_dir / f"debug_{name}_01_before_tap.png")
            _screenshot(ss_before)
            # 点击
            _tap(*COORDS["home_search_box"])
            time.sleep(0.25)
            # 截图验证：点击后
            ss_after = str(self.ss_dir / f"debug_{name}_02_after_tap.png")
            _screenshot(ss_after)
            print(f"    对比截图: {ss_before} vs {ss_after}")
        else:
            input(f"  请在首页点击搜索框，按回车...")

    # --- 步骤2: 输入小区名 ---
    def step_type_name(self, name: str):
        """搜索页 → 输入小区名"""
        print(f"  [2/8] 输入 '{name}'...")
        if self.mode == "auto":
            # 点击输入框
            _tap(*COORDS["search_input_field"])
            time.sleep(0.3)
            # 用 uiautomator2 清空 + 输入（最可靠的清空方式）
            try:
                global _device
                if _device is None:
                    _device = u2.connect()
                _device.clear_text()
                time.sleep(0.2)
                _device.send_keys(name)
            except:
                # 回退：直接 _type
                _type(name)
            time.sleep(1.0)
            # 按回车搜索
            subprocess.run("adb shell input keyevent 66", shell=True, capture_output=True)
            time.sleep(1.2)
        else:
            ss_path = str(self.ss_dir / f"search_{name}.png")
            input(f"  请输入 '{name}' 并截图搜索结果保存到 {ss_path}，按回车...")

    # --- 步骤3: 点击搜索结果 → 进入小区统计信息页 ---
    def step_select_result(self, name: str):
        print(f"  [3/8] 点击搜索结果...")
        if self.mode == "auto":
            # 直接点校准好的搜索结果第一条位置
            _tap(*COORDS["search_first_result"])
            time.sleep(1.2)
            # 截图验证
            ss = str(self.ss_dir / f"debug_{name}_03_community_page.png")
            _screenshot(ss)
        else:
            input(f"  请点击 '{name}' 的搜索结果进入统计信息页，按回车...")

    # --- 步骤4: 点击「历史成交记录」→ 进入成交详情页 ---
    def step_enter_sale_detail(self, name: str):
        print(f"  [4/8] 点击「历史成交记录」...")
        self._stats_info = {}  # 统计信息
        if self.mode == "auto":
            ss_path = str(self.ss_dir / f"debug_{name}_04_stats_page.png")
            _screenshot(ss_path)
            time.sleep(0.2)
            
            # OCR 定位按钮，同时解析统计信息
            ocr = get_ocr()
            if hasattr(ocr, "__call__") and type(ocr).__name__ == "RapidOCR":
                results, _ = ocr(ss_path)
            else:
                results = ocr.readtext(ss_path)

            # 收集全部 OCR 文本用于解析统计数字
            all_texts = []
            for item in results:
                if hasattr(item, '__len__') and len(item) >= 2:
                    if hasattr(item[1], 'lower'):
                        all_texts.append(str(item[1]))
                    else:
                        all_texts.append(str(item[1][0]) if isinstance(item[1], (list, tuple)) else str(item[1]))

            all_text = " ".join(all_texts)
            self._stats_info = parse_stats_page(all_text)

            clicked = False
            for item in results:
                if hasattr(item, '__len__') and len(item) >= 2:
                    if hasattr(item[1], 'lower'):
                        text = item[1]
                        box = item[0]
                    else:
                        text = item[1][0] if isinstance(item[1], (list, tuple)) else str(item[1])
                        box = item[0]
                    
                    text = str(text)
                    if "历史成交" in text:
                        xs = [p[0] for p in box]
                        ys = [p[1] for p in box]
                        cx = int(sum(xs) / len(xs))
                        cy = int(sum(ys) / len(ys))
                        xr = cx / EMULATOR_WIDTH
                        yr = cy / EMULATOR_HEIGHT
                        print(f"    定位到「{text}」({xr:.3f}, {yr:.3f})")
                        _tap(xr, yr)
                        time.sleep(1.5)
                        clicked = True
                        break
            
            if not clicked:
                print(f"    ✗ 未找到历史成交记录，该小区在小程序未收录，跳过")
                self._skip_community = True
                return
        else:
            input(f"  请点击「历史成交记录」按钮进入详情页，按回车...")

    # --- 步骤5: 截取房产成交记录（默认tab）---
    def step_capture_sale(self, name: str) -> list[dict]:
        """成交详情页默认显示房产成交 → 滚动截取(按日期截止) → OCR → 去重"""
        print(f"  [5/8] 截取房产成交记录...")
        records = []
        seen = set()
        debug = {"screens": []}
        MAX_SCREENS = 20  # 最大滚动次数
        if self.mode == "auto":
            for i in range(MAX_SCREENS):
                ss_path = str(self.ss_dir / f"sale_{name}_{i}.png")
                _screenshot(ss_path)
                raw_text = ocr_text(ss_path)

                # 检查是否已无数据
                if "暂无历史成交记录" in raw_text:
                    print(f"    第{i+1}屏显示暂无记录，停止滚动")
                    break

                recs = ocr_parse_transactions(ss_path, mode="sale")

                # 加载重试（仅第1屏）
                if i == 0 and not recs:
                    for retry in range(3):
                        print(f"    等待加载... (重试{retry+1}/3)")
                        time.sleep(1.0)
                        _screenshot(ss_path)
                        raw_text = ocr_text(ss_path)
                        recs = ocr_parse_transactions(ss_path, mode="sale")
                        if recs:
                            break

                for r in recs:
                    key = f"{r.get('date','')}_{r.get('area','')}_{r.get('layout','')}"
                    if key not in seen:
                        seen.add(key)
                        records.append(r)

                debug["screens"].append({"file": ss_path, "ocr_text": raw_text,"parsed": len(recs)})

                # 决定是否继续滚动
                should_stop = False
                if _CUTOFF:
                    dates = [parse_date(r.get("date","")) for r in recs if r.get("date")]
                    valid_dates = [d for d in dates if d]
                    if any(d < _CUTOFF for d in valid_dates):
                        print(f"    发现早于 {_CUTOFF.strftime('%Y-%m-%d')} 的记录，停止滚动")
                        should_stop = True
                if "已加载全部数据" in raw_text or "全部数据" in raw_text:
                    print("    检测到「已加载全部数据」，停止滚动")
                    should_stop = True
                if i >= 1 and not recs:
                    should_stop = True
                if should_stop:
                    break
                _scroll_up()
        else:
            for i in range(MAX_SCREENS):
                ss_path = str(self.ss_dir / f"sale_{name}_{i}.png")
                if i == 0:
                    action = input(f"  请截图第1屏房产成交保存到 {ss_path}，按回车")
                else:
                    action = input(f"  请滚动后截图第{i+1}屏保存到 {ss_path}，按回车(无则按 n)")
                if action.lower() == "n":
                    break
                if os.path.exists(ss_path):
                    raw_text = ocr_text(ss_path)
                    recs = ocr_parse_transactions(ss_path, mode="sale")
                    for r in recs:
                        key = f"{r.get('date','')}_{r.get('area','')}_{r.get('layout','')}"
                        if key not in seen:
                            seen.add(key)
                            records.append(r)
                    debug["screens"].append({"file": ss_path, "ocr_text": raw_text, "parsed": len(recs)})

        debug["total_parsed"] = len(records)
        debug_path = self.ss_dir / f"debug_{name}_sale.json"
        with open(debug_path, "w", encoding="utf-8") as f:
            json.dump(debug, f, ensure_ascii=False, indent=2)
        ocr_csv = self.ss_dir / "ocr_records.csv"
        header = not ocr_csv.exists()
        with open(ocr_csv, "a", newline="", encoding="utf-8-sig") as f:
            if header:
                f.write("小区名称,类型,日期,面积,户型,单价(元/㎡),总价(万)\n")
            for r in records:
                f.write(f"{name},sale,{r.get('date','')},{r.get('area','')},{r.get('layout','')},{r.get('unit_price','')},{r.get('total_price','')}\n")
        # 累积 OCR 原文
        _accumulate_ocr_log(name, "sale", debug.get("screens", []))
        print(f"    识别到 {len(records)} 条成交记录")
        return records

    # --- 步骤6: 切换租赁成交并截取 ---
    def step_capture_rental(self, name: str) -> list[dict]:
        """点击「租赁成交」tab → 滚动截取(按日期截止) → OCR → 去重"""
        print(f"  [6/8] 截取租赁成交记录...")
        records = []
        seen = set()
        debug = {"screens": []}
        MAX_SCREENS = 20
        if self.mode == "auto":
            _tap(*COORDS["detail_tab_rental"])
            time.sleep(1.0)
            for i in range(MAX_SCREENS):
                ss_path = str(self.ss_dir / f"rental_{name}_{i}.png")
                _screenshot(ss_path)
                raw_text = ocr_text(ss_path)

                if "暂无租赁成交记录" in raw_text:
                    print(f"    第{i+1}屏显示暂无记录，停止滚动")
                    break

                recs = ocr_parse_transactions(ss_path, mode="rental")

                # 加载重试（仅第1屏）
                if i == 0 and not recs:
                    for retry in range(3):
                        print(f"    等待加载... (重试{retry+1}/3)")
                        time.sleep(1.0)
                        _screenshot(ss_path)
                        raw_text = ocr_text(ss_path)
                        recs = ocr_parse_transactions(ss_path, mode="rental")
                        if recs:
                            break

                for r in recs:
                    key = f"{r.get('date','')}_{r.get('area','')}_{r.get('layout','')}"
                    if key not in seen:
                        seen.add(key)
                        records.append(r)
                debug["screens"].append({"file": ss_path, "ocr_text": raw_text, "parsed": len(recs)})

                # 决定是否继续
                should_stop = False
                if _CUTOFF:
                    dates = [parse_date(r.get("date","")) for r in recs if r.get("date")]
                    valid_dates = [d for d in dates if d]
                    if any(d < _CUTOFF for d in valid_dates):
                        print(f"    发现早于 {_CUTOFF.strftime('%Y-%m-%d')} 的记录，停止滚动")
                        should_stop = True
                if "已加载全部数据" in raw_text or "全部数据" in raw_text:
                    print("    检测到「已加载全部数据」，停止滚动")
                    should_stop = True
                if i >= 1 and not recs:
                    should_stop = True
                if should_stop:
                    break
                _scroll_up()
        else:
            for i in range(MAX_SCREENS):
                ss_path = str(self.ss_dir / f"rental_{name}_{i}.png")
                if i == 0:
                    action = input(f"  请切换到租赁成交tab，截图第1屏保存到 {ss_path}，按回车")
                else:
                    action = input(f"  请滚动后截图第{i+1}屏保存到 {ss_path}，按回车(无则按 n)")
                if action.lower() == "n":
                    break
                if os.path.exists(ss_path):
                    raw_text = ocr_text(ss_path)
                    recs = ocr_parse_transactions(ss_path, mode="rental")
                    for r in recs:
                        key = f"{r.get('date','')}_{r.get('area','')}_{r.get('layout','')}"
                        if key not in seen:
                            seen.add(key)
                            records.append(r)
                    debug["screens"].append({"file": ss_path, "ocr_text": raw_text, "parsed": len(recs)})

        debug["total_parsed"] = len(records)
        debug_path = self.ss_dir / f"debug_{name}_rental.json"
        with open(debug_path, "w", encoding="utf-8") as f:
            json.dump(debug, f, ensure_ascii=False, indent=2)
        ocr_csv = self.ss_dir / "ocr_records.csv"
        header = not ocr_csv.exists()
        with open(ocr_csv, "a", newline="", encoding="utf-8-sig") as f:
            if header:
                f.write("小区名称,类型,日期,面积,户型,月租金(元)\n")
            for r in records:
                f.write(f"{name},rental,{r.get('date','')},{r.get('area','')},{r.get('layout','')},{r.get('monthly_rent','')}\n")
        _accumulate_ocr_log(name, "rental", debug.get("screens", []))
        print(f"    识别到 {len(records)} 条租赁记录")
        return records

    # --- 步骤7: 滑动返回首页 ---
    def step_go_home(self, n: int = 2):
        print(f"  [7/8] 返回首页...")
        if self.mode == "auto":
            for _ in range(n):
                _swipe_back()
                time.sleep(0.4)
        else:
            input(f"  请返回首页，按回车继续下一个...")


# ============================================================
# 主流程
# ============================================================

OUTPUT_HEADER = [
    "小区名称", "商圈", "建成年份", "在售套数",
    "成交记录数", "租赁记录数", "户型匹配组数", "状态",
]


def process_communities(csv_input: str, csv_output: str, mode: str = "manual",
                        start_from: int = 0, months: int = 3,
                        cutoff_date: str = None, max_communities: int = 0,
                        out_dir: str = "data", append_mode: bool = True):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_output = str(out_dir / Path(csv_output).name)
    ss_dir = out_dir / "screenshots"
    ss_dir.mkdir(parents=True, exist_ok=True)

    file_mode = "a" if append_mode else "w"

    # 设置滚动截止日期
    set_scroll_cutoff(months=months, cutoff_date=cutoff_date)

    print(f"\n{'='*60}")
    print(f"行舟深房自动化查询")
    print(f"输入: {csv_input}")
    print(f"输出目录: {out_dir} (模式: {'追加' if append_mode else '覆盖'})")
    cut_info = cutoff_date if cutoff_date else f"近{months}个月"
    print(f"模式: {mode} | 截止: {cut_info} | 起始: 第{start_from+1}个")
    print(f"{'='*60}")

    if mode == "auto" and not touch_check_device():
        print("错误: 未检测到 ADB 设备")
        sys.exit(1)

    # 异常文件
    exc_csv = out_dir / "exception.csv"
    exc_header = not exc_csv.exists() if append_mode else True

    with open(csv_input, "r", encoding="utf-8-sig") as f:
        reader = list(csv.DictReader(f))

    print(f"共 {len(reader)} 个小区\n")

    if mode == "auto":
        print("预初始化 OCR（首次需下载模型）...")
        get_ocr()
        print("")

    if start_from > 0:
        reader = reader[start_from:]

    bot = MiniProgramBot(mode=mode)
    bot.ss_dir = ss_dir  # override screenshot dir

    # 断点续传
    existing = set()
    if append_mode and os.path.exists(csv_output):
        with open(csv_output, "r", encoding="utf-8-sig") as f:
            for row in csv.DictReader(f):
                existing.add(row.get("小区名称", ""))

    out_f = open(csv_output, file_mode, newline="", encoding="utf-8-sig")
    writer = csv.DictWriter(out_f, fieldnames=OUTPUT_HEADER)
    if not append_mode or not os.path.getsize(csv_output):
        writer.writeheader()

    # 小区租售比单独文件
    ratio_csv = out_dir / "小区租售比结果.csv"
    ratio_fields = [
        "小区名称", "商圈", "建成年份", "在售套数", "房屋总数",
        "统计在售数量", "在售率(%)", "历史统计成交", "换手率(%)",
        "成交记录数", "租赁记录数", "均价(元/㎡)", "每平米月租(元)",
        "年化租金(元/㎡)", "租售比(年)", "租金收益率(%)",
    ]
    ratio_out = open(ratio_csv, file_mode, newline="", encoding="utf-8-sig")
    ratio_writer = csv.DictWriter(ratio_out, fieldnames=ratio_fields)
    if not append_mode or not os.path.getsize(ratio_csv):
        ratio_writer.writeheader()

    # 户型租售比单独文件
    layout_csv = out_dir / "户型租售比结果.csv"
    layout_fields = [
        "小区名称", "商圈", "建成年份", "户型",
        "成交记录数", "租赁记录数", "均价(元/㎡)", "每平米月租(元)",
        "租售比(年)", "租金收益率(%)",
    ]
    layout_out = open(layout_csv, file_mode, newline="", encoding="utf-8-sig")
    layout_writer = csv.DictWriter(layout_out, fieldnames=layout_fields)
    if not append_mode or not os.path.getsize(layout_csv):
        layout_writer.writeheader()

    # OCR 记录文件
    ocr_csv = out_dir / "ocr_records.csv"
    ocr_header = (not append_mode or not ocr_csv.exists())

    # 异常写入函数
    def _log_exception(name: str, reason: str, detail: str = ""):
        with open(exc_csv, "a" if (append_mode or exc_csv.exists()) else "w",
                  newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            if not append_mode and exc_header:
                w.writerow(["小区名称", "异常原因", "详细信息"])
            w.writerow([name, reason, detail[:500]])

    processed = 0
    try:
        for i, row in enumerate(reader):
            name = row.get("小区名称", "")
            sd = row.get("商圈", "")
            yr = row.get("建成年份", "")
            stock = row.get("在售套数", "")

            print(f"\n[{start_from+i+1}/{len(reader)+start_from}] {name} ({sd})")

            if name in existing:
                print(f"  已处理，跳过")
                continue

            try:
                # 执行流程
                bot._skip_community = False  # 重置跳过标记
                bot.step_click_search(name)
                bot.step_type_name(name)
                bot.step_select_result(name)
                bot.step_enter_sale_detail(name)

                if getattr(bot, "_skip_community", False):
                    _log_exception(name, "not exist", "未找到历史成交记录")
                    writer.writerow({"小区名称": name, "商圈": sd, "状态": "未收录"})
                    out_f.flush()
                    bot.step_go_home(n=1)
                    processed += 1
                    existing.add(name)
                    continue

                sale_records = bot.step_capture_sale(name)
                rental_records = bot.step_capture_rental(name)
                matches = match_and_calculate(sale_records, rental_records, months=months)
                bot.step_go_home()

                # 小区级别平均租售比 + 户型分组
                avg_ratio, layout_ratios = _calc_community_ratio(sale_records, rental_records)
                total_units_str = row.get("房屋总数", "") or row.get("unit_count", "")
                total_units = int(total_units_str) if total_units_str else None

                # 在售率和换手率
                stats = getattr(bot, "_stats_info", {})
                on_sale = stats.get("统计在售数量")
                hist_deal = stats.get("历史统计成交")
                sale_rate = round(on_sale / total_units * 100, 1) if on_sale and total_units else None
                turnover_rate = round(hist_deal / total_units * 100, 1) if hist_deal and total_units else None

                if avg_ratio:
                    row_data = {
                        "小区名称": name, "商圈": sd, "建成年份": yr,
                        "在售套数": stock, "房屋总数": total_units,
                        "统计在售数量": on_sale, "在售率(%)": sale_rate,
                        "历史统计成交": hist_deal, "换手率(%)": turnover_rate,
                        **avg_ratio,
                    }
                    ratio_writer.writerow(row_data)
                    ratio_out.flush()

                # 写入户型租售比
                if layout_ratios:
                    for loft, lr in layout_ratios.items():
                        layout_writer.writerow({
                            "小区名称": name, "商圈": sd, "建成年份": yr, "户型": loft,
                            **lr,
                        })
                    layout_out.flush()
                    print(f"  → {len(layout_ratios)} 种户型租售比: {', '.join(layout_ratios.keys())}")

                # 写入处理日志
                status = f"{len(matches)}组户型" if matches else "无户型匹配"
                writer.writerow({
                    "小区名称": name, "商圈": sd, "建成年份": yr, "在售套数": stock,
                    "成交记录数": len(sale_records), "租赁记录数": len(rental_records),
                    "户型匹配组数": len(matches), "状态": status,
                })
                out_f.flush()

                processed += 1
                existing.add(name)
                if max_communities and processed >= max_communities:
                    print(f"\n  已达上限 ({max_communities} 个)，停止")
                    raise StopIteration()

            except StopIteration:
                raise
            except Exception as e:
                import traceback
                detail = traceback.format_exc()
                print(f"  ✗ 异常: {e}")
                _log_exception(name, "error", detail)
                writer.writerow({"小区名称": name, "商圈": sd, "状态": "异常"})
                out_f.flush()
                processed += 1
                existing.add(name)
                if max_communities and processed >= max_communities:
                    print(f"\n  已达上限 ({max_communities} 个)，停止")
                    raise StopIteration()
                try:
                    bot.step_go_home(n=1)
                except:
                    pass

    except (KeyboardInterrupt, StopIteration):
        print(f"\n中断! 已处理 {processed} 个")
    finally:
        out_f.close()
        ratio_out.close()
        layout_out.close()

    _flush_ocr_log(out_dir)
    print(f"\n完成! {processed} 个小区 → {csv_output}")
    print(f"小区租售比 → {ratio_csv}")
    print(f"户型租售比 → {layout_csv}")
    print(f"异常记录 → {exc_csv}")


# ============================================================
# CLI
# ============================================================

if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser(description="行舟深房小程序自动化查询")
    sp = p.add_subparsers(dest="cmd")

    auto = sp.add_parser("auto", help="全自动模式 (ADB)")
    auto.add_argument("--csv", required=True)
    auto.add_argument("--output", default="data/租售比结果_户型租售比_福田.csv")
    auto.add_argument("--outdir", default="data", help="输出目录 (所有CSV/截图)")
    auto.add_argument("--append", action="store_true", default=True, help="追加模式 (默认)")
    auto.add_argument("--overwrite", action="store_true", help="覆盖模式")
    auto.add_argument("--start-from", type=int, default=0)
    auto.add_argument("--months", type=int, default=3, help="匹配近N个月数据")
    auto.add_argument("--cutoff-date", default=None, help="截止日期(如 2026-01-01)，优先级高于 --months")
    auto.add_argument("--limit", type=int, default=0, help="最多处理N个小区(0=无限制)")

    manual = sp.add_parser("manual", help="半自动模式 (手动截图)")
    manual.add_argument("--csv", required=True)
    manual.add_argument("--output", default="data/租售比结果.csv")
    manual.add_argument("--outdir", default="data", help="输出目录")
    manual.add_argument("--append", action="store_true", default=True)
    manual.add_argument("--overwrite", action="store_true")
    manual.add_argument("--start-from", type=int, default=0)
    manual.add_argument("--months", type=int, default=3)
    manual.add_argument("--cutoff-date", default=None, help="截止日期(如 2026-01-01)")
    manual.add_argument("--limit", type=int, default=0, help="最多处理N个小区(0=无限制)")

    args = p.parse_args()
    if args.cmd in ("auto", "manual"):
        append_mode = not getattr(args, "overwrite", False)
        process_communities(args.csv, args.output, mode=args.cmd,
                           start_from=args.start_from, months=args.months,
                           cutoff_date=getattr(args, "cutoff_date", None),
                           max_communities=getattr(args, "limit", 0),
                           out_dir=getattr(args, "outdir", "data"),
                           append_mode=append_mode)
    else:
        p.print_help()
