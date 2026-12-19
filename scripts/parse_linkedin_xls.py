#!/usr/bin/env python3
"""Parse official Framez LinkedIn Page Analytics .xls exports + live DOM snapshot.

Inputs (under reports/linkedin/):
  - content__*.xls   (Metrics + All posts sheets)
  - visitors__*.xls  (Visitor metrics sheet)
  - followers__*.xls (New followers sheet)
  - live_dom.json    (Fallback + total follower count from mac-mini ego-browser)

Outputs:
  - reports/latest-linkedin.json
  - reports/linkedin-YYYY-MM-DD.json
"""

import datetime
import json
import pathlib
import re
import xlrd

JOB_DIR = pathlib.Path(__file__).resolve().parent.parent
REPORT_DIR = JOB_DIR / "reports"
LI_DIR = REPORT_DIR / "linkedin"


def clean_dashes(s):
    if s is None:
        return ""
    return str(s).replace(" \u2014 ", ", ").replace("\u2014", ": ").replace("\u2013", "-").replace("--", "-")


def to_num(val):
    if val is None or val == "":
        return 0.0
    if isinstance(val, (int, float)):
        return float(val)
    try:
        return float(str(val).replace(",", "").strip().rstrip("%"))
    except Exception:
        return 0.0


def parse_date_cell(val, datemode):
    if isinstance(val, (int, float)) and val > 20000:
        try:
            dt = xlrd.xldate_as_datetime(val, datemode)
            return dt.date().isoformat()
        except Exception:
            pass
    s = str(val or "").strip()
    for fmt in ("%m/%d/%Y", "%Y-%m-%d", "%d/%m/%Y", "%b %d, %Y", "%m/%d/%y"):
        try:
            return datetime.datetime.strptime(s, fmt).date().isoformat()
        except Exception:
            continue
    return None


def find_header_row(sheet, must_contain="Date"):
    for r in range(min(10, sheet.nrows)):
        row = [str(sheet.cell_value(r, c)).strip() for c in range(sheet.ncols)]
        if any(must_contain.lower() == x.lower() for x in row):
            return r, row
    return None, []


def parse_daily_sheet(wb, sheet_name_hint, must_col="Date"):
    target = None
    for nm in wb.sheet_names():
        if sheet_name_hint.lower() in nm.lower():
            target = wb.sheet_by_name(nm)
            break
    if target is None:
        target = wb.sheet_by_index(0)
    hrow, headers = find_header_row(target, must_col)
    if hrow is None:
        return [], []
    rows = []
    for r in range(hrow + 1, target.nrows):
        d = parse_date_cell(target.cell_value(r, 0), wb.datemode)
        if not d:
            continue
        rec = {"date": d}
        for c in range(1, len(headers)):
            key = headers[c].strip()
            if not key:
                continue
            rec[key] = to_num(target.cell_value(r, c))
        rows.append(rec)
    return headers, rows


def parse_posts_sheet(wb):
    target = None
    for nm in wb.sheet_names():
        if "post" in nm.lower():
            target = wb.sheet_by_name(nm)
            break
    if target is None:
        return []
    hrow, headers = find_header_row(target, "Created date")
    if hrow is None:
        hrow, headers = find_header_row(target, "Post title")
    if hrow is None:
        return []
    posts = []
    for r in range(hrow + 1, target.nrows):
        raw = {headers[c].strip(): target.cell_value(r, c) for c in range(len(headers)) if headers[c].strip()}
        title = clean_dashes(str(raw.get("Post title", "")).strip())
        if not title:
            continue
        cdate = parse_date_cell(raw.get("Created date", ""), wb.datemode)
        posts.append({
            "created_date": cdate,
            "title": re.sub(r"\s+", " ", title)[:160],
            "post_type": clean_dashes(str(raw.get("Post type", "")).strip()),
            "impressions": int(round(to_num(raw.get("Impressions", 0)))),
            "clicks": int(round(to_num(raw.get("Clicks", 0)))),
            "ctr": round(to_num(raw.get("Click through rate (CTR)", raw.get("CTR", 0))), 4),
            "reactions": int(round(to_num(raw.get("Likes", raw.get("Reactions", 0))))),
            "comments": int(round(to_num(raw.get("Comments", 0)))),
            "reposts": int(round(to_num(raw.get("Reposts", 0)))),
            "engagement_rate": round(to_num(raw.get("Engagement rate", 0)), 4),
            "link": str(raw.get("Post link", "")).strip(),
        })
    return posts


def sum_window(rows, start_d, end_d, key_map):
    matched = [r for r in rows if start_d <= r["date"] <= end_d]
    out = {"days_count": len(matched), "start": start_d, "end": end_d}
    for out_k, col_candidates in key_map.items():
        total = 0.0
        for r in matched:
            for c in col_candidates:
                if c in r:
                    total += float(r[c])
                    break
        out[out_k] = int(round(total))
    return out


def newest_file(pattern):
    files = sorted(LI_DIR.glob(pattern), key=lambda p: p.stat().st_mtime, reverse=True)
    return files[0] if files else None


def main():
    dom_path = LI_DIR / "live_dom.json"
    dom = json.loads(dom_path.read_text(encoding="utf-8")) if dom_path.exists() else {}
    today = (datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=8)).date()

    out = {
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "company_id": dom.get("company_id", "31036893"),
        "company_name": "Frame Events & Productions",
        "followers_total": ((dom.get("tabs") or {}).get("content") or {}).get("followers_total"),
        "sources": {"content": None, "visitors": None, "followers": None},
        "windows": {},
        "top_posts_nov14_dec14": [],
        "top_posts_all": [],
    }

    content_file = newest_file("content__*.xls")
    visitors_file = newest_file("visitors__*.xls")
    followers_file = newest_file("followers__*.xls")

    c_rows, c_posts = [], []
    if content_file:
        wb = xlrd.open_workbook(str(content_file))
        _, c_rows = parse_daily_sheet(wb, "Metrics", "Date")
        c_posts = parse_posts_sheet(wb)
        out["sources"]["content"] = {"type": "xls", "file": content_file.name, "rows": len(c_rows), "posts": len(c_posts)}

    v_rows = []
    if visitors_file:
        wb = xlrd.open_workbook(str(visitors_file))
        _, v_rows = parse_daily_sheet(wb, "Visitor metrics", "Date")
        out["sources"]["visitors"] = {"type": "xls", "file": visitors_file.name, "rows": len(v_rows)}

    f_rows = []
    if followers_file:
        wb = xlrd.open_workbook(str(followers_file))
        _, f_rows = parse_daily_sheet(wb, "New followers", "Date")
        out["sources"]["followers"] = {"type": "xls", "file": followers_file.name, "rows": len(f_rows)}

    c_keys = {
        "impressions_organic": ["Impressions (organic)"],
        "impressions_sponsored": ["Impressions (sponsored)"],
        "impressions_total": ["Impressions (total)"],
        "clicks_organic": ["Clicks (organic)"],
        "clicks_sponsored": ["Clicks (sponsored)"],
        "clicks_total": ["Clicks (total)"],
        "reactions_total": ["Reactions (total)", "Likes (total)"],
        "comments_total": ["Comments (total)"],
        "reposts_total": ["Reposts (total)"],
    }
    v_keys = {
        "page_views_total": ["Total page views (total)", "Overview page views (total)"],
        "unique_visitors_total": ["Total unique visitors (total)", "Overview unique visitors (total)"],
    }
    f_keys = {
        "followers_organic": ["Organic followers"],
        "followers_sponsored": ["Sponsored followers"],
        "followers_total_new": ["Total followers"],
    }

    def build_window(start_d, end_d):
        cs = sum_window(c_rows, start_d, end_d, c_keys) if c_rows else {}
        vs = sum_window(v_rows, start_d, end_d, v_keys) if v_rows else {}
        fs = sum_window(f_rows, start_d, end_d, f_keys) if f_rows else {}
        imp = cs.get("impressions_total", 0)
        clk = cs.get("clicks_total", 0)
        eng_actions = clk + cs.get("reactions_total", 0) + cs.get("comments_total", 0) + cs.get("reposts_total", 0)
        er = round((eng_actions / imp) * 100, 2) if imp > 0 else 0.0
        ctr = round((clk / imp) * 100, 2) if imp > 0 else 0.0
        return {
            "start": start_d,
            "end": end_d,
            "content": cs,
            "visitors": vs,
            "followers": fs,
            "engagement_rate_pct": er,
            "ctr_pct": ctr,
            "data_range_available": {
                "content_min": min((r["date"] for r in c_rows), default=None),
                "content_max": max((r["date"] for r in c_rows), default=None),
            },
        }

    out["windows"]["nov14_dec14_2026"] = build_window("2026-11-14", "2026-12-14")
    out["windows"]["last_30d"] = build_window((today - datetime.timedelta(days=29)).isoformat(), today.isoformat())

    # Active 15th-to-15th cycle
    if today.day >= 15:
        sy, sm = today.year, today.month
        ey, em = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
    else:
        sy, sm = (today.year - 1, 12) if today.month == 1 else (today.year, today.month - 1)
        ey, em = today.year, today.month
    out["windows"]["active_cycle"] = build_window(f"{sy:04d}-{sm:02d}-15", f"{ey:04d}-{em:02d}-15")

    posts_sorted = sorted(c_posts, key=lambda x: x.get("impressions", 0), reverse=True)
    out["top_posts_all"] = posts_sorted[:10]
    out["top_posts_nov14_dec14"] = [
        p for p in posts_sorted if p.get("created_date") and "2026-11-14" <= p["created_date"] <= "2026-12-14"
    ][:10]

    # Save exact outputs
    latest_path = REPORT_DIR / "latest-linkedin.json"
    dated_path = REPORT_DIR / f"linkedin-{today.isoformat()}.json"
    latest_path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    dated_path.write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({
        "status": "ok",
        "followers_total": out["followers_total"],
        "sources": out["sources"],
        "nov14_dec14": out["windows"]["nov14_dec14_2026"],
        "top_posts_count": len(out["top_posts_nov14_dec14"]),
    }, indent=2))


if __name__ == "__main__":
    main()
