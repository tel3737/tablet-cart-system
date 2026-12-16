import os
import json
from datetime import datetime, timezone, timedelta
from playwright.sync_api import sync_playwright
import ddddocr

EIP_USER = os.environ.get("EIP_USERNAME")
EIP_PASS = os.environ.get("EIP_PASSWORD")

def fetch_eip_borrow_data():
    records = []
    error_msg = ""
    login_success = False
    ocr_tried = []
    debug_info = {}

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
            response = page.goto("https://eip.tyc.edu.tw/tyeip/login.aspx", wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(1500)
            
            debug_info["http_status"] = response.status if response else "no_response"

            # 最多嘗試 5 次
            for attempt in range(1, 6):
                # 若已經在 main.aspx，直接跳出迴圈
                if "login.aspx" not in page.url.lower():
                    login_success = True
                    break

                captcha_img = page.locator('#imgCAPTCHA')
                captcha_img.wait_for(state="visible", timeout=10000)
                
                # 截取驗證碼圖片進行 OCR 辨識
                img_bytes = captcha_img.screenshot()
                captcha_text = ocr.classification(img_bytes).strip()
                ocr_tried.append(f"第{attempt}次:{captcha_text}")

                # 填入帳號、密碼、驗證碼
                page.locator('#txtUSER').fill(EIP_USER)
                page.locator('#txtPSW').fill(EIP_PASS)
                page.locator('#txtCAPTCHA').fill(captcha_text)

                dialog_msg = []
                page.once("dialog", lambda dialog: (dialog_msg.append(dialog.message), dialog.accept()))

                # 點擊登入按鈕
                page.locator('#btnLOGIN').click()

                # 明確等待網址離開 login.aspx（最多等 10 秒）
                try:
                    page.wait_for_url(lambda url: "login.aspx" not in url.lower(), timeout=10000)
                    login_success = True
                    page.wait_for_load_state("domcontentloaded")
                    page.wait_for_timeout(2000)
                    break
                except:
                    # 10 秒內仍停留在 login.aspx，代表驗證碼錯誤，重新整理再試
                    error_msg = f"第{attempt}次登入未跳轉 (彈窗:{''.join(dialog_msg)})"
                    page.reload(wait_until="domcontentloaded")
                    page.wait_for_timeout(1500)

            # ==========================================
            # 🎉 登入成功！接下來前往「平板車借用」頁面
            # ==========================================
            if login_success:
                debug_info["after_login_title"] = page.title()
                page.screenshot(path="main_page_success.png")
                
                # 👇 下一步：在這裡加入點擊或前往「設備/平板車借用」的程式碼

        except Exception as e:
            error_msg = str(e)
            page.screenshot(path="error_screen.png")

        tz = timezone(timedelta(hours=8))
        now_str = datetime.now(tz).strftime("%Y-%m-%d %H:%M:%S")

        output = {
            "last_updated": now_str,
            "login_status": "success" if login_success else "failed",
            "current_url": page.url,
            "debug_info": debug_info,
            "ocr_log": ocr_tried,
            "error_message": error_msg,
            "records": records
        }

        browser.close()

    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    fetch_eip_borrow_data()
