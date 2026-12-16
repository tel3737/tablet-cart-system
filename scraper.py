import os
import json
from datetime import datetime, timezone, timedelta
from playwright.sync_api import sync_playwright

EIP_USER = os.environ.get("EIP_USERNAME")
EIP_PASS = os.environ.get("EIP_PASSWORD")

def fetch_eip_borrow_data():
    records = []
    
    with sync_playwright() as p:
        # 啟動無頭瀏覽器
        browser = p.chromium.launch(headless=True)
        context = browser.new_context()
        page = context.new_page()
        
        # 1. 前往桃園市教育入口網登入頁
        page.goto("https://eip.tyc.edu.tw/tyeip/login.aspx", wait_until="networkidle")
        
        # 2. 填入帳號密碼並送出 (需依實際網頁 input 的 id 或 name 微調)
        # 常見 ASP.NET 登入欄位名稱範例，實際部署前可用 F12 確認
        page.fill('input[type="text"]', EIP_USER)
        page.fill('input[type="password"]', EIP_PASS)
        page.click('input[type="submit"], button[type="submit"]')
        
        # 等待登入跳轉完成
        page.wait_for_load_state("networkidle")
        
        # 3. 導向「設備/平板車借用查詢」頁面 (請替換為登入後的實際借用系統網址)
        # page.goto("https://eip.tyc.edu.tw/tyeip/設備借用實際路徑...", wait_until="networkidle")
        
        # 4. 解析借用表格資料 (以下為輸出結構範例)
        # 實際抓取時會用 page.locator("table tr") 迴圈讀取每一列
        tz = timezone(timedelta(hours=8))
        now_str = datetime.now(tz).strftime("%Y-%m-%d %H:%M:%S")
        
        output = {
            "last_updated": now_str,
            "login_status": "success" if "login.aspx" not in page.url else "failed",
            "current_url": page.url,
            "records": records
        }
        
        browser.close()
        
    # 5. 將結果存成 data.json 供前端網頁讀取
    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

if __name__ == "__main__":
    fetch_eip_borrow_data()
