import os
import re
import json
from datetime import datetime, timezone, timedelta
from bs4 import BeautifulSoup
from playwright.sync_api import sync_playwright
import ddddocr

EIP_USER = os.environ.get("EIP_USERNAME")
EIP_PASS = os.environ.get("EIP_PASSWORD")
CLASSTABLE_BASE = "http://classtable.qpjh.tyc.edu.tw/classtable/"

TABLET_CARTS = [
    {"id": "14", "name": "平板 iPad - A車"},
    {"id": "15", "name": "平板 iPad - B車"},
    {"id": "16", "name": "平板 iPad - C車"},
    {"id": "10", "name": "平板 iPad - D車"},
    {"id": "11", "name": "平板 iPad - E車"},
    {"id": "12", "name": "平板 iPad - F車"},
    {"id": "13", "name": "平板 iPad 借用8台 -1"},
    {"id": "19", "name": "平板 iPad 借用8台 -2"},
    {"id": "18", "name": "平板 Surface - 2車"},
]

def extract_tables_from_frame(frame):
    return frame.evaluate("""() => {
        const results = [];
        const tables = Array.from(document.querySelectorAll('table'));
        for (const tbl of tables) {
            const txt = tbl.innerText || '';
            if (txt.includes('節') || txt.includes('預約') || /\\d{1,2}\\/\\d{1,2}\\s*\\([一二三四五六日]\\)/.test(txt)) {
                const rows = Array.from(tbl.querySelectorAll('tr')).map(tr => 
                    Array.from(tr.querySelectorAll('th, td')).map(cell => cell.innerText.trim())
                ).filter(r => r.some(c => c !== ''));
                if (rows.length > 0) {
                    results.push(rows);
                }
            }
        }
        return results;
    }""")

def collect_borrowed_teachers(carts_data):
    teachers = set()
    date_header_re = re.compile(r'^(\d{1,2}/\d{1,2}\s*\([一二三四五六日]\))')
    period_re = re.compile(r'^(晨間|早自習|早修|午餐|午膳|午休|第[一二三四五六七八1-8]節)')

    for cart in carts_data:
        for tbl in cart.get("raw_tables", []):
            for row in tbl:
                for cell in row:
                    if not cell:
                        continue
                    trimmed = cell.strip()
                    m = date_header_re.match(trimmed)
                    if m:
                        lines = [
                            re.sub(r'[\t\u00A0]+', ' ', line).strip()
                            for line in trimmed.splitlines()
                        ]
                        lines = [l for l in lines if l and m.group(1) not in l and l != '預約']
                        for i in range(len(lines)):
                            clean_l = lines[i].replace(' ', '')
                            if period_re.match(clean_l) and len(clean_l) <= 12:
                                if i + 1 < len(lines):
                                    next_clean = lines[i + 1].replace(' ', '')
                                    if not period_re.match(next_clean):
                                        t_name = re.sub(r'^預約\s*', '', lines[i + 1]).strip()
                                        if t_name and not re.search(r'第[一二三四五六七八1-8]節', t_name):
                                            teachers.add(t_name)
    return list(teachers)

def parse_teacher_page_by_geometry(page):
    """利用瀏覽器渲染後的真實畫面座標 (X, Y) 對齊星期欄位與節次，並過濾全形空白"""
    raw_items = page.evaluate("""() => {
        const cells = Array.from(document.querySelectorAll('td, th'));
        const results = [];
        for (const el of cells) {
            if (el.querySelector('td, th')) continue;
            const rect = el.getBoundingClientRect();
            if (rect.width === 0 || rect.height === 0) continue;
            // 清除全形空白 \u00A0 與多餘換行
            const text = el.innerText.replace(/\\u00A0/g, ' ').split('\\n').map(s => s.trim()).filter(Boolean).join(' / ');
            if (!text) continue;
            results.push({
                x: Math.round(rect.left + rect.width / 2),
                y: Math.round(rect.top + rect.height / 2),
                top: Math.round(rect.top),
                bottom: Math.round(rect.bottom),
                text: text
            });
        }
        return results;
    }""")

    dow_chars = ["一", "二", "三", "四", "五", "六", "日"]
    day_headers = []
    period_rows = []

    for item in raw_items:
        clean = re.sub(r'[\s/]+', '', item["text"])
        dm = re.search(r'(\d{3})\.(\d{1,2})\.(\d{1,2})', clean)
        if dm:
            roc_y, m_val, d_val = int(dm.group(1)), int(dm.group(2)), int(dm.group(3))
            dt = datetime(roc_y + 1911, m_val, d_val)
            day_headers.append({"dow": dow_chars[dt.weekday()], "x": item["x"], "priority": 2})
        else:
            for d_char in dow_chars:
                if clean in [d_char, f"星期{d_char}", f"週{d_char}"]:
                    day_headers.append({"dow": d_char, "x": item["x"], "priority": 1})

    date_only_headers = [h for h in day_headers if h["priority"] == 2]
    if len(date_only_headers) >= 3:
        day_headers = date_only_headers

    num_map = {'1':'一','2':'二','3':'三','4':'四','5':'五','6':'六','7':'七','8':'八'}
    for item in raw_items:
        clean = re.sub(r'[\s/]+', '', item["text"])
        pm = re.match(r'^(晨間|早自習|午餐|午休|第[一二三四五六七八1-8]節)$', clean)
        if pm:
            raw_p = pm.group(1)
            if raw_p in ["晨間", "早自習"]:
                p_std = "晨間"
            elif raw_p in ["午餐", "午休"]:
                p_std = raw_p
            else:
                ch = re.sub(r'[第節]', '', raw_p)
                ch = num_map.get(ch, ch)
                p_std = f"第{ch}節"
            period_rows.append({
                "period": p_std,
                "top": item["top"],
                "bottom": item["bottom"]
            })

    parsed_grid = {}
    if not day_headers or not period_rows:
        return parsed_grid

    for item in raw_items:
        txt = item["text"].replace("\u00a0", "").strip()
        clean = re.sub(r'[\s/]+', '', txt)
        if (not clean or
            re.search(r'\d{3}\.\d{1,2}\.\d{1,2}', clean) or
            re.match(r'^(晨間|早自習|午餐|午休|第[一二三四五六七八九1-9]節)$', clean) or
            clean in ["上", "下", "上午", "下午"] or
            "︴" in txt):
            continue

        best_day = None
        min_dx = 26
        for h in day_headers:
            dx = abs(item["x"] - h["x"])
            if dx < min_dx:
                min_dx = dx
                best_day = h["dow"]

        best_period = None
        for pr in period_rows:
            if pr["top"] - 4 <= item["y"] <= pr["bottom"] + 4:
                best_period = pr["period"]
                break

        if best_day and best_period:
            parsed_grid.setdefault(best_day, {})[best_period] = txt

    return parsed_grid

def fetch_classtable_for_teachers(context, teacher_names):
    teacher_schedules = {}
    if not teacher_names:
        return teacher_schedules

    page = context.new_page()
    try:
        page.goto(CLASSTABLE_BASE, wait_until="domcontentloaded", timeout=20000)
        page.wait_for_timeout(2000)

        all_html = page.content()
        for f in page.frames:
            try:
                all_html += "\n" + f.content()
            except:
                pass

        soup = BeautifulSoup(all_html, "html.parser")

        teacher_code_map = {}
        for opt in soup.find_all("option"):
            txt = opt.get_text(strip=True)
            val = opt.get("value", "").strip()
            if "｜" in txt and val:
                parts = txt.split("｜", 1)
                teacher_code_map[parts[1].strip()] = val

        yt_val = "115,1"
        for opt in soup.find_all("option", selected=True):
            v = opt.get("value", "").strip()
            if "," in v:
                yt_val = v
                break

        week_options = []
        for opt in soup.find_all("option"):
            txt = opt.get_text(strip=True)
            val = opt.get("value", "").strip()
            m = re.search(r'第(\d+)週\((\d+)\.(\d+)\.(\d+)[～~](\d+)\.(\d+)\.(\d+)\)', txt)
            if m and val:
                week_options.append({
                    "weekno": val,
                    "start_md": (int(m.group(3)), int(m.group(4))),
                    "end_md": (int(m.group(6)), int(m.group(7)))
                })

        tz = timezone(timedelta(hours=8))
        now = datetime.now(tz)
        target_weekno = "16"
        for w in week_options:
            if w["start_md"] <= (now.month, now.day) <= w["end_md"]:
                target_weekno = w["weekno"]
                break

        for t_name in teacher_names:
            code = teacher_code_map.get(t_name)
            if not code:
                continue

            # 1. 優先抓取「當週課表」（含調代課異動）
            week_url = f"{CLASSTABLE_BASE}down.asp?sqlstr={code}&type=teacher&class=week&weekno={target_weekno}&selArrange=L&selWindow=Left&yt={yt_val}"
            page.goto(week_url, wait_until="domcontentloaded", timeout=15000)
            page.wait_for_timeout(800)

            if "連線已中斷" in page.content():
                page.goto(CLASSTABLE_BASE, wait_until="domcontentloaded")
                page.wait_for_timeout(1500)
                page.goto(week_url, wait_until="domcontentloaded")
                page.wait_for_timeout(800)

            merged_grid = parse_teacher_page_by_geometry(page)

            # 2. 備援機制：同時抓取「學期基本課表（class=basic）」
            # 若當週課表該節因調課或跨組教學顯示空白，自動以基本課表補齊該節次的原班級與科目
            basic_url = f"{CLASSTABLE_BASE}down.asp?sqlstr={code}&type=teacher&class=basic&selArrange=L&selWindow=Left&yt={yt_val}"
            page.goto(basic_url, wait_until="domcontentloaded", timeout=15000)
            page.wait_for_timeout(700)
            basic_grid = parse_teacher_page_by_geometry(page)

            for dow, periods in basic_grid.items():
                merged_grid.setdefault(dow, {})
                for p_name, course_val in periods.items():
                    if not merged_grid[dow].get(p_name):
                        merged_grid[dow][p_name] = course_val

            teacher_schedules[t_name] = {
                "code": code,
                "weekno": target_weekno,
                "schedule": merged_grid
            }

    except Exception as e:
        print("抓取課表錯誤:", e)
    finally:
        page.close()

    return teacher_schedules

def fetch_eip_borrow_data():
    carts_data = []
    teacher_schedules = {}
    error_msg = ""
    login_success = False
    ocr_tried = []

    ocr = ddddocr.DdddOcr(show_ad=False)

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=True,
            args=["--disable-blink-features=AutomationControlled"]
        )
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
            viewport={"width": 1280, "height": 800}
        )
        page = context.new_page()

        try:
            page.goto("https://eip.tyc.edu.tw/tyeip/login.aspx", wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(1500)

            for attempt in range(1, 6):
                if "login.aspx" not in page.url.lower():
                    login_success = True
                    break

                captcha_img = page.locator('#imgCAPTCHA')
                captcha_img.wait_for(state="visible", timeout=10000)
                img_bytes = captcha_img.screenshot()
                captcha_text = ocr.classification(img_bytes).strip()
                ocr_tried.append(f"第{attempt}次:{captcha_text}")

                page.locator('#txtUSER').fill(EIP_USER)
                page.locator('#txtPSW').fill(EIP_PASS)
                page.locator('#txtCAPTCHA').fill(captcha_text)

                dialog_msg = []
                page.once("dialog", lambda dialog: (dialog_msg.append(dialog.message), dialog.accept()))
                page.locator('#btnLOGIN').click()

                try:
                    page.wait_for_url(lambda url: "login.aspx" not in url.lower(), timeout=10000)
                    login_success = True
                    page.wait_for_load_state("domcontentloaded")
                    page.wait_for_timeout(2000)
                    break
                except:
                    error_msg = f"第{attempt}次登入未跳轉 (彈窗:{''.join(dialog_msg)})"
                    page.reload(wait_until="domcontentloaded")
                    page.wait_for_timeout(1500)

            if login_success:
                menu_btn = page.locator('.ic_RoomReservation').first
                menu_btn.wait_for(state="visible", timeout=15000)
                menu_btn.click()

                page.wait_for_timeout(3000)
                target_frame = None
                for f in page.frames:
                    if f.locator('#ddlRoomList').count() > 0:
                        target_frame = f
                        break

                if not target_frame and len(context.pages) > 1:
                    page = context.pages[-1]
                    page.wait_for_load_state("domcontentloaded")
                    page.wait_for_timeout(2000)
                    for f in page.frames:
                        if f.locator('#ddlRoomList').count() > 0:
                            target_frame = f
                            break

                if not target_frame:
                    raise Exception("找不到 #ddlRoomList 下拉選單")

                for cart in TABLET_CARTS:
                    tables_data = []
                    for retry in range(2):
                        target_frame.locator('#ddlRoomList').select_option(value=cart["id"])
                        page.wait_for_timeout(500)
                        target_frame.locator('#lnkSearch').click()
                        try:
                            page.wait_for_load_state("networkidle", timeout=10000)
                        except:
                            pass
                        page.wait_for_timeout(2500)

                        tables_data = extract_tables_from_frame(target_frame)
                        if len(tables_data) > 0:
                            break

                    carts_data.append({
                        "cart_id": cart["id"],
                        "cart_name": cart["name"],
                        "raw_tables": tables_data
                    })

                borrowed_teachers = collect_borrowed_teachers(carts_data)
                teacher_schedules = fetch_classtable_for_teachers(context, borrowed_teachers)

        except Exception as e:
            error_msg = str(e)
            page.screenshot(path="error_screen.png")

        tz = timezone(timedelta(hours=8))
        now_str = datetime.now(tz).strftime("%Y-%m-%d %H:%M:%S")

        output = {
            "last_updated": now_str,
            "login_status": "success" if login_success else "failed",
            "ocr_log": ocr_tried,
            "error_message": error_msg,
            "teacher_schedules": teacher_schedules,
            "carts": carts_data
        }

        browser.close()

    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    fetch_eip_borrow_data()
