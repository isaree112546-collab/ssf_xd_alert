"""fetch_ca.py — เรียก SET corporate-action API แล้วบันทึกเป็น CSV (เฉพาะ XD เงินปันผลสด)

ใช้:
  python fetch_ca.py --api-key "YOUR_KEY"
  SET_API_KEY="YOUR_KEY" python fetch_ca.py
  python fetch_ca.py --min-news-date 2026-11-25 --out set_ca.csv
  python fetch_ca.py --ssf MINT,BCH,TQM --out xd.csv

หมายเหตุ: ตามเอกสาร SET ส่ง key ทาง HTTP header ชื่อ `api-key` (ไม่ใช่ query parameter)
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
from datetime import date, datetime
from typing import Any, Optional

import requests

URL = "https://marketplace.set.or.th/api/public/reference-data/corporate-action"
PROFILE_URL = "https://marketplace.set.or.th/api/public/reference-data/security-profile"  # query: reportDate=YYYY-MM-DD
DEFAULT_MIN_NEWS_DATE = date(2026, 11, 25)

DEFAULT_SSF_STOCKS: set[str] = {
    "ADVANC", "AEONTS", "AMATA", "AOT", "AP", "AWC", "BA", "BAM", "BANPU", "BAY",
    "BBL", "BCH", "BCP", "BCPG", "BDMS", "BEC", "BEM", "BGRIM", "BH", "BJC",
    "BLA", "BLAND", "CBG", "CENTEL", "CHG", "CK", "CKP", "COM7", "CPALL", "CPF",
    "CPN", "CRC", "DELTA", "DTAC", "EASTW", "EGCO", "EPG", "ERW", "GFPT", "GLOBAL",
    "GPSC", "GULF", "GUNKUL", "HANA", "HMPRO", "ICHI", "IRPC", "IVL", "JMT", "KBANK",
    "KCE", "KKP", "KTB", "KTC", "LH", "LPN", "M", "MAJOR", "MBK", "MEGA",
    "MINT", "MTC", "OR", "ORI", "OSP", "PLANB", "PRM", "PSH", "PSL", "PTG",
    "PTT", "PTTEP", "PTTGC", "QH", "RATCH", "S", "SAMART", "SAWAD", "SCB", "SCC",
    "SCGP", "SGP", "SIRI", "SPALI", "SPCG", "SPRC", "STA", "STECON", "STGT", "TASCO",
    "TCAP", "THAI", "THANI", "THG", "TISCO", "TKN", "TOA", "TOP", "TPIPL", "TPIPP",
    "TQM", "TRUE", "TTA", "TTB", "TTW", "TU", "TVO", "UNIQ", "VNG", "WHA", "WHAUP",
}


def fetch(api_key: str, url: str = URL, params: Optional[dict[str, str]] = None,
          retries: int = 4, timeout: int = 30) -> Any:
    last = ""
    for i in range(retries):
        try:
            r = requests.get(
                url,
                params=params,
                headers={"api-key": api_key, "Accept": "application/json"},
                timeout=timeout,
            )
            if r.status_code == 200:
                return r.json()
            last = f"HTTP {r.status_code} ({url}): {r.text[:200]}"
            if r.status_code in (401, 403, 404):  # key ผิด/ไม่มีสิทธิ์: ลองซ้ำไม่ช่วย
                break
        except requests.RequestException as exc:
            last = f"{url}: {exc}"
        time.sleep(1.5 * 2 ** i)
    raise RuntimeError(f"เรียก API ไม่สำเร็จ: {last}")


def shrink(node: Any, n: int = 3) -> Any:
    """ตัดทุก list ให้เหลือ n รายการแรก ไว้ดูโครงสร้าง response"""
    if isinstance(node, list):
        return [shrink(x, n) for x in node[:n]]
    if isinstance(node, dict):
        return {k: shrink(v, n) for k, v in node.items()}
    return node


def pdate(v: Any) -> Optional[date]:
    s = str(v or "").strip()[:10]
    for f in ("%Y-%m-%d", "%d/%m/%Y", "%Y%m%d"):
        try:
            d = datetime.strptime(s, f).date()
            return d.replace(year=d.year - 543) if d.year > 2400 else d
        except ValueError:
            pass
    return None


def to_rows(
    payload: dict[str, Any],
    ssf: Optional[set[str]] = DEFAULT_SSF_STOCKS,
    min_news_date: Optional[date] = DEFAULT_MIN_NEWS_DATE,
) -> list[list[Any]]:
    """caType CD: signDate = วัน XD, offeringPrice = ปันผล/หุ้น, announceDate = วันแจ้งข่าว
    กรองเฉพาะหุ้นใน ssf และวันประกาศข่าว (announceDate) >= min_news_date"""
    groups: dict[tuple[Optional[date], str, date], list[float]] = {}
    for rec in payload.get("corporateActions") or []:
        if str(rec.get("caType", "")).upper() != "CD":
            continue
        stock = str(rec.get("securitySymbol") or "").strip().upper()
        xd = pdate(rec.get("signDate"))
        ann = pdate(rec.get("announceDate"))
        raw_amt = rec.get("offeringPrice")

        if not stock or not xd or raw_amt in (None, ""):
            continue
        if ssf is not None and stock not in ssf:
            continue
        if min_news_date is not None and (ann is None or ann < min_news_date):
            continue

        try:
            amt = float(raw_amt)
        except (TypeError, ValueError):
            continue

        groups.setdefault((ann, stock, xd), []).append(amt)

    rows = []
    for (ann, stock, xd), amounts in sorted(groups.items(), key=lambda kv: (kv[0][2], kv[0][1])):
        ann_str = ann.strftime("%d/%m/%Y") if ann else ""
        extra = round(sum(amounts[1:]), 6) if len(amounts) > 1 else ""
        rows.append([ann_str, stock, xd.strftime("%d/%m/%Y"), amounts[0], extra])
    return rows


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--api-key", default=os.getenv("SET_API_KEY", ""))
    ap.add_argument(
        "--ssf",
        default="",
        help="รายชื่อหุ้นคั่นด้วย comma (ว่าง = ใช้รายชื่อหุ้นชุดเริ่มต้นตาม SQL; ใส่ ALL เพื่อเอาทุกตัว)",
    )
    ap.add_argument(
        "--min-news-date",
        default=DEFAULT_MIN_NEWS_DATE.isoformat(),
        help="กรองวันประกาศข่าวตั้งแต่ YYYY-MM-DD เป็นต้นไป (ใส่ NONE เพื่อไม่กรองวันประกาศ)",
    )
    ap.add_argument("--out", default="set_ca.csv")
    ap.add_argument(
        "--profile-sample",
        action="store_true",
        help="เรียก security-profile แล้วบันทึกตัวอย่าง response (ย่อแล้ว) เป็น profile_sample.json",
    )
    ap.add_argument("--report-date", default=date.today().isoformat(), help="YYYY-MM-DD (ใช้กับ --profile-sample)")
    a = ap.parse_args()

    if not a.api_key:
        print("ต้องระบุ API key (--api-key หรือตัวแปร SET_API_KEY)", file=sys.stderr)
        return 2

    if a.profile_sample:
        data = fetch(a.api_key, PROFILE_URL, {"reportDate": a.report_date})
        with open("profile_sample.json", "w", encoding="utf-8") as f:
            json.dump(shrink(data), f, ensure_ascii=False, indent=2)
        print(f"บันทึกตัวอย่างแล้ว -> profile_sample.json (reportDate={a.report_date})")
        return 0

    if a.ssf.strip().upper() == "ALL":
        ssf_filter: Optional[set[str]] = None
    elif a.ssf.strip():
        ssf_filter = {s.strip().upper() for s in a.ssf.split(",") if s.strip()}
    else:
        ssf_filter = DEFAULT_SSF_STOCKS

    if a.min_news_date.strip().upper() == "NONE":
        min_news_date: Optional[date] = None
    else:
        min_news_date = pdate(a.min_news_date)
        if min_news_date is None:
            print(f"รูปแบบ --min-news-date ไม่ถูกต้อง: {a.min_news_date}", file=sys.stderr)
            return 2

    payload = fetch(a.api_key)
    rows = to_rows(payload, ssf=ssf_filter, min_news_date=min_news_date)
    with open(a.out, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["DATE", "STOCK", "xd", "ปันผล", "EXTRA DIVIDEND"])
        w.writerows(rows)

    print(
        f"ข้อมูล ณ {payload.get('asOfDate')} (min_news_date={min_news_date}, stocks={len(ssf_filter) if ssf_filter is not None else 'ALL'}) "
        f"— บันทึก {len(rows)} แถว -> {a.out}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
