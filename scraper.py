import os
import json
from datetime import datetime, timezone, timedelta
from playwright.sync_api import sync_playwright
import ddddocr

EIP_USER = os.environ.get("EIP_USERNAME")
EIP_PASS = os.environ.get("EIP_PASSWORD")

# 定義所有要查詢的平板車代碼與名稱（依 A~F 車、8台、Surface 順序排列）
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

def fetch_eip_borrow_data():
    carts_data = []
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

            # 1. 登入流程（最多嘗試 5 次辨識驗證碼）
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

            # 2. 進入專科教室預約系統，依序查詢每台平板車
            if login_success:
                # 點擊「專科教室預約」按鈕
                menu_btn = page.locator('.ic_RoomReservation').first
                menu_btn.wait_for(state="visible", timeout=15000)
                menu_btn.click()

                # 等待下拉選單 #ddlRoomList 出現（考慮可能開在新分頁或 iframe 中）
                page.wait_for_timeout(3000)
                target_frame = None
                for f in page.frames:
                    if f.locator('#ddlRoomList').count() > 0:
                        target_frame = f
                        break
                
                if not target_frame:
                    # 檢查是否有開啟新分頁
                    if len(context.pages) > 1:
                        page = context.pages[-1]
                        page.wait_for_load_state("domcontentloaded")
                        page.wait_for_timeout(2000)
                        for f in page.frames:
                            if f.locator('#ddlRoomList').count() > 0:
                                target_frame = f
                                break

                if not target_frame:
                    raise Exception("找不到 #ddlRoomList 下拉選單")

                # 依序查詢 9 台平板車
                for cart in TABLET_CARTS:
                    target_frame.locator('#ddlRoomList').select_option(value=cart["id"])
                    target_frame.locator('#lnkSearch').click()
                    
                    # 等待 ASP.NET PostBack 查詢結果更新
                    page.wait_for_timeout(2000)

                    # 擷取畫面上的預約表格資料（自動抓取所有表格列與文字區塊）
                    tables_data = target_frame.evaluate("""() => {
                        const results = [];
                        // 找出所有包含「節」或「預約」的表格或區塊
                        const tables = Array.from(document.querySelectorAll('table'));
                        for (const tbl of tables) {
                            const txt = tbl.innerText || '';
                            if (txt.includes('節') || txt.includes('預約')) {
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

                    carts_data.append({
                        "cart_id": cart["id"],
                        "cart_name": cart["name"],
                        "raw_tables": tables_data
                    })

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
            "carts": carts_data
        }

        browser.close()

    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    fetch_eip_borrow_data()
