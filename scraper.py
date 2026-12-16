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
    period_re = re.compile(r'^(晨間|早自習|早修|午餐|午膳|午休|第[一二三四五六七八1-8]節)$')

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
                            if period_re.match(lines[i].replace(' ', '')):
                                if i + 1 < len(lines) and not period_re.match(lines[i + 1].replace(' ', '')):
                                    t_name = re.sub(r'^預約\s*', '', lines[i + 1]).strip()
                                    if t_name and not re.search(r'第[一二三四五六七八1-8]節', t_name):
                                        teachers.add(t_name)
    return list(teachers)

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

        dow_chars = ["一", "二", "三", "四", "五", "六", "日"]

        for t_name in teacher_names:
            code = teacher_code_map.get(t_name)
            if not code:
                continue

            # 改回原本能正常輸出資料的 selArrange=L
            url = f"{CLASSTABLE_BASE}down.asp?sqlstr={code}&type=teacher&class=week&weekno={target_weekno}&selArrange=L&selWindow=Left&yt={yt_val}"
            page.goto(url, wait_until="domcontentloaded", timeout=15000)
            page.wait_for_timeout(900)

            tbl_html = page.content()
            if "連線已中斷" in tbl_html:
                page.goto(CLASSTABLE_BASE, wait_until="domcontentloaded")
                page.wait_for_timeout(1500)
                page.goto(url, wait_until="domcontentloaded")
                page.wait_for_timeout(900)
                tbl_html = page.content()

            t_soup = BeautifulSoup(tbl_html, "html.parser")
            parsed_grid = {}

            for table in t_soup.find_all("table"):
                rows = table.find_all("tr")
                if len(rows) < 5:
                    continue

                # 尋找包含「日期（如 115.12.16）」或「星期一～五」的那一列，精準對應每一欄的真實星期幾
                col_to_dow = {}
                header_row_idx = -1

                for r_idx, r in enumerate(rows):
                    cells_txt = [re.sub(r'\s+', '', c.get_text()) for c in r.find_all(["th", "td"])]
                    temp_map = {}
                    for c_idx, h_txt in enumerate(cells_txt):
                        # 優先比對民國日期，例如 115.12.16 -> 轉成西元 2026-12-16 算出真實星期幾
                        dm = re.search(r'(\d{3})\.(\d{1,2})\.(\d{1,2})', h_txt)
                        if dm:
                            roc_y, m_val, d_val = int(dm.group(1)), int(dm.group(2)), int(dm.group(3))
                            dt = datetime(roc_y + 1911, m_val, d_val)
                            temp_map[c_idx] = dow_chars[dt.weekday()]
                        else:
                            for d_char in dow_chars:
                                if h_txt in [d_char, f"星期{d_char}", f"週{d_char}"]:
                                    temp_map[c_idx] = d_char
                    if len(temp_map) >= 5:
                        col_to_dow = temp_map
                        header_row_idx = r_idx
                        break

                if header_row_idx != -1:
                    for r in rows[header_row_idx + 1:]:
                        cells = [c.get_text(" / ", strip=True) for c in r.find_all(["th", "td"])]
                        if not cells:
                            continue

                        # 從非星期欄位中找出節次名稱（例如 第 / 一 / 節 -> 第一節）
                        non_day_text = "".join(
                            re.sub(r'[\s/]+', '', cells[i])
                            for i in range(len(cells))
                            if i not in col_to_dow
                        )
                        p_match = re.search(r'(晨間|早自習|午餐|午休|第[一二三四五六七八1-8]節)', non_day_text)
                        if p_match:
                            raw_p = p_match.group(1)
                            num_map = {'1':'一','2':'二','3':'三','4':'四','5':'五','6':'六','7':'七','8':'八'}
                            if raw_p in ["晨間", "早自習"]:
                                p_std = "晨間"
                            elif raw_p in ["午餐", "午休"]:
                                p_std = raw_p
                            else:
                                ch = re.sub(r'[第節]', '', raw_p)
                                ch = num_map.get(ch, ch)
                                p_std = f"第{ch}節"

                            for col_idx, d_char in col_to_dow.items():
                                if col_idx < len(cells):
                                    course_info = re.sub(r'\s+', ' ', cells[col_idx]).strip()
                                    if course_info and course_info != "/":
                                        parsed_grid.setdefault(d_char, {})[p_std] = course_info
                    if parsed_grid:
                        break

            teacher_schedules[t_name] = {
                "code": code,
                "weekno": target_weekno,
                "schedule": parsed_grid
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
