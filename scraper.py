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

    # 初始化 ddddocr 辨識器
    ocr = ddddocr.DdddOcr(show_ad=False)

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        )
        page = context.new_page()

        try:
            page.goto("https://eip.tyc.edu.tw/tyeip/login.aspx", wait_until="networkidle", timeout=30000)

            # 最多嘗試 5 次（避免單次驗證碼辨識誤差導致失敗）
            for attempt in range(1, 6):
                # 等待驗證碼圖片載入完成
                captcha_img = page.locator('#login1_imgCaptcha')
                captcha_img.wait_for(state="visible", timeout=10000)
                
                # 直接截取驗證碼圖片元素的二進位資料進行 OCR 辨識
                img_bytes = captcha_img.screenshot()
                captcha_text = ocr.classification(img_bytes).strip()
                ocr_tried.append(f"第{attempt}次:{captcha_text}")

                # 填入帳號、密碼、驗證碼
                page.locator('#login1_UserName').fill(EIP_USER)
                page.locator('#login1_Password').fill(EIP_PASS)
                page.locator('#login1_txtCaptcha').fill(captcha_text)

                # 攔截可能出現的 JavaScript alert 警告視窗（例如「驗證碼錯誤」）
                dialog_msg = []
                page.once("dialog", lambda dialog: (dialog_msg.append(dialog.message), dialog.accept()))

                # 點擊登入按鈕
                page.locator('#login1_LoginButton').click()
                page.wait_for_load_state("networkidle", timeout=15000)

                # 檢查是否已經跳離 login.aspx
                if "login.aspx" not in page.url.lower():
                    login_success = True
                    page.screenshot(path="login_success.png")
                    break
                else:
                    error_msg = f"第{attempt}次登入停留原頁 (提示: {''.join(dialog_msg)})"
                    page.screenshot(path=f"retry_{attempt}.png")
                    # 重新整理頁面取得新的驗證碼再試
                    page.reload(wait_until="networkidle")

            # ==========================================
            # 🎉 登入成功後，接下來前往「平板車/設備借用」頁面
            # ==========================================
            if login_success:
                # 這裡暫時先記錄登入後跳轉的首頁網址，方便你確認下一步要進入哪個選單
                pass

        except Exception as e:
            error_msg = str(e)
            page.screenshot(path="error_screen.png")

        tz = timezone(timedelta(hours=8))
        now_str = datetime.now(tz).strftime("%Y-%m-%d %H:%M:%S")

        output = {
            "last_updated": now_str,
            "login_status": "success" if login_success else "failed",
            "current_url": page.url,
            "ocr_log": ocr_tried,
            "error_message": error_msg,
            "records": records
        }

        browser.close()

    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    fetch_eip_borrow_data()
