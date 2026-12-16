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
            page.wait_for_timeout(2000)
            
            debug_info["http_status"] = response.status if response else "no_response"
            debug_info["page_title"] = page.title()

            # 最多嘗試 5 次
            for attempt in range(1, 6):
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

                # 攔截可能出現的 JavaScript 警告視窗
                dialog_msg = []
                page.once("dialog", lambda dialog: (dialog_msg.append(dialog.message), dialog.accept()))

                # 精準點擊你查到的登入按鈕 #btnLOGIN
                page.locator('#btnLOGIN').click()
                
                # 等待頁面跳轉或載入完成
                try:
                    page.wait_for_load_state("networkidle", timeout=8000)
                except:
                    page.wait_for_timeout(3000)

                # 檢查是否已跳離 login.aspx
                if "login.aspx" not in page.url.lower():
                    login_success = True
                    page.screenshot(path="login_success.png")
                    break
                else:
                    # 嘗試讀取網頁上的紅色錯誤提示文字（若非 alert 彈窗）
                    page_text = page.locator('body').inner_text()
                    hint = ""
                    for keyword in ["驗證碼錯誤", "密碼錯誤", "帳號錯誤", "失敗", "不正確"]:
                        if keyword in page_text:
                            hint = keyword
                            break
                    
                    error_msg = f"第{attempt}次登入停留原頁 (彈窗:{''.join(dialog_msg)} / 頁面提示:{hint})"
                    page.screenshot(path=f"retry_{attempt}.png")
                    page.reload(wait_until="domcontentloaded")
                    page.wait_for_timeout(2000)

            # ==========================================
            # 登入成功後，後續在此讀取平板車借用資料
            # ==========================================
            if login_success:
                debug_info["after_login_title"] = page.title()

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
