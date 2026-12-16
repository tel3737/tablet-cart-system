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

        # 放寬週次選項比對：支援全形/半形括號、有無民國年、點或斜線分隔日期
        week_options = []
        default_weekno = "16"
        for opt in soup.find_all("option"):
            txt = opt.get_text(strip=True)
            val = opt.get("value", "").strip()
            if not val:
                continue
            if opt.has_attr("selected") and val.isdigit():
                default_weekno = val

            # 匹配格式如：第17週(115.12.20～115.12.26) 或 第17週（12/20~12/26）
            m = re.search(
                r'第\s*(\d+)\s*週[\(（]\s*(?:\d{2,4}[\./-])?(\d{1,2})[\./-](\d{1,2})\s*[～~至-]\s*(?:\d{2,4}[\./-])?(\d{1,2})[\./-](\d{1,2})\s*[\)）]',
                txt
            )
            if m:
                week_options.append({
                    "weekno": val,
                    "start_md": (int(m.group(2)), int(m.group(3))),
                    "end_md": (int(m.group(4)), int(m.group(5)))
                })

        tz = timezone(timedelta(hours=8))
        now = datetime.now(tz)

        for t_name, md_set in teacher_dates.items():
            code = teacher_code_map.get(t_name)
            if not code:
                continue

            target_weeks = set()
            for md in md_set:
                matched = False
                for w in week_options:
                    if date_in_week(md, w["start_md"], w["end_md"]):
                        target_weeks.add(w["weekno"])
                        matched = True
                        break

                # 若下拉選單未成功匹配到週次，改用日期差自動推算週別（每跨過一個週日 +1 週）
                if not matched:
                    m_val, d_val = md
                    yr = now.year + 1 if (now.month == 12 and m_val == 1) else now.year
                    try:
                        target_dt = datetime(yr, m_val, d_val).date()
                        today_dt = now.date()
                        # 計算兩個日期各自所屬週的週日，相減除以 7 即為週次差
                        today_sunday = today_dt - timedelta(days=(today_dt.weekday() + 1) % 7)
                        target_sunday = target_dt - timedelta(days=(target_dt.weekday() + 1) % 7)
                        week_diff = (target_sunday - today_sunday).days // 7
                        base_wk = int(default_weekno) if default_weekno.isdigit() else 16
                        target_weeks.add(str(base_wk + week_diff))
                    except:
                        target_weeks.add(default_weekno)

            merged_by_dow = {}
            merged_by_md = {}

            for wk in sorted(target_weeks, key=lambda x: int(x) if x.isdigit() else 0):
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
                "weeks": sorted(list(target_weeks)),
                "by_date": merged_by_md,
                "schedule": merged_by_dow
            }

    except Exception as e:
        print("抓取課表錯誤:", e)
    finally:
        page.close()

    return teacher_schedules
