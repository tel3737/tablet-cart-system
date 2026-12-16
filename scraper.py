def fetch_classtable_for_teachers(context, teacher_dates):
    teacher_schedules = {}
    if not teacher_dates:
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

        # 偵測目前首頁預設選中的週次（例如 "16"）
        default_weekno = "16"
        for opt in soup.find_all("option"):
            txt = opt.get_text(strip=True)
            val = opt.get("value", "").strip()
            if val and val.isdigit() and ("週" in txt):
                if opt.has_attr("selected"):
                    default_weekno = val
                    break

        # 固定抓取「本週」與「下一週」（例如 ["16", "17"]），確保跨週調課 100% 抓得到
        base_wk = int(default_weekno) if default_weekno.isdigit() else 16
        target_weeks = [str(base_wk), str(base_wk + 1)]

        tz = timezone(timedelta(hours=8))
        now = datetime.now(tz)

        for t_name, md_set in teacher_dates.items():
            code = teacher_code_map.get(t_name)
            if not code:
                continue

            merged_by_dow = {}
            merged_by_md = {}

            # 1. 依序抓取「本週」與「下一週」的課表（如 weekno=16 與 weekno=17）
            for wk in target_weeks:
                week_url = f"{CLASSTABLE_BASE}down.asp?sqlstr={code}&type=teacher&class=week&weekno={wk}&selArrange=L&selWindow=Left&yt={yt_val}"
                page.goto(week_url, wait_until="domcontentloaded", timeout=15000)
                page.wait_for_timeout(800)

                if "連線已中斷" in page.content():
                    page.goto(CLASSTABLE_BASE, wait_until="domcontentloaded")
                    page.wait_for_timeout(1500)
                    page.goto(week_url, wait_until="domcontentloaded")
                    page.wait_for_timeout(800)

                w_dow, w_md = parse_teacher_page_by_geometry(page)
                for dow, periods in w_dow.items():
                    merged_by_dow.setdefault(dow, {}).update(periods)
                for md_str, periods in w_md.items():
                    merged_by_md.setdefault(md_str, {}).update(periods)

            # 2. 備援機制：同時抓取基本課表（class=basic）補齊空白節次
            basic_url = f"{CLASSTABLE_BASE}down.asp?sqlstr={code}&type=teacher&class=basic&selArrange=L&selWindow=Left&yt={yt_val}"
            page.goto(basic_url, wait_until="domcontentloaded", timeout=15000)
            page.wait_for_timeout(700)
            b_dow, _ = parse_teacher_page_by_geometry(page)

            for dow, periods in b_dow.items():
                merged_by_dow.setdefault(dow, {})
                for p_name, course_val in periods.items():
                    if not merged_by_dow[dow].get(p_name):
                        merged_by_dow[dow][p_name] = course_val

            dow_chars = ["一", "二", "三", "四", "五", "六", "日"]
            for (m_val, d_val) in md_set:
                md_str = f"{m_val}/{d_val}"
                yr = now.year + 1 if (now.month == 12 and m_val == 1) else now.year
                try:
                    d_char = dow_chars[datetime(yr, m_val, d_val).weekday()]
                    if d_char in b_dow:
                        merged_by_md.setdefault(md_str, {})
                        for p_name, course_val in b_dow[d_char].items():
                            if not merged_by_md[md_str].get(p_name):
                                merged_by_md[md_str][p_name] = course_val
                except:
                    pass

            teacher_schedules[t_name] = {
                "code": code,
                "weeks": target_weeks,
                "by_date": merged_by_md,
                "schedule": merged_by_dow
            }

    except Exception as e:
        print("抓取課表錯誤:", e)
    finally:
        page.close()

    return teacher_schedules
