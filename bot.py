#!/usr/bin/env python3
"""BOT แจ้งเตือนข่าวสารภาครัฐ (อย. กองอาหาร) -> Slack Incoming Webhook

ทำงานบน GitHub Actions: ดึงหน้ารายการข่าวของ อย. เทียบกับ state/seen.json
แล้วโพสต์เฉพาะเรื่องใหม่ที่เกี่ยวข้องเข้า Slack ผ่าน webhook (SLACK_WEBHOOK_URL)

MODE=probe : ทดสอบเข้าเว็บ อย. เท่านั้น ไม่ส่ง Slack ไม่แก้ state
MODE=live  : ทำงานจริง (รอบแรกที่ยังไม่มี state จะบันทึกรายการปัจจุบันเป็นฐาน ไม่แจ้งย้อนหลัง)
"""
import html as htmllib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

BASE = "https://food.fda.moph.go.th"
PAGES = [
    ("ข่าวประชาสัมพันธ์", f"{BASE}/press-release/category/news1/"),
    ("ข่าวสารด้านกฎหมายอาหาร", f"{BASE}/press-release/category/news2/"),
    ("แจ้งเตือนผู้บริโภค-ความปลอดภัยอาหาร", f"{BASE}/consumer-alertnews/category/food-safety-news"),
    ("เลขสารบบอาหารที่ถูกเพิกถอน", f"{BASE}/consumer-alertnews/category/serial-number-was-withdrawn"),
]
STATE_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "state", "seen.json")
MAX_LINKS_PER_PAGE = 30
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

# ---- ตัวกรองความเกี่ยวข้อง (ตรวจจากชื่อเรื่อง) ----
# "ชา" ต้องเป็นคำเดี่ยว เพื่อไม่ให้ไปติดคำอย่าง "ประชาชน"
TEA_STANDALONE = re.compile(r"(?<![ก-๙])ชา(?![ก-๙])")
KEYWORDS = [
    "ชาจากพืช", "ชาเขียว", "ชาผง", "ใบชา", "น้ำชา", "มัทฉะ", "matcha", "เครื่องดื่ม",
    "นมปรุงแต่ง", "นมโค", "นม ", "ฉลาก", "อาหารจัดรวม", "โฆษณา", "วัตถุเจือปน",
    "น้ำตาล", "ผลิตภัณฑ์เสริมอาหาร", "อาหารเสริม", "สารปนเปื้อน", "สารพิษ", "ตกค้าง", "ปนเปื้อน", "โลหะหนัก", "สารหนู", "โพรไบโอติก",
    "GMP", "GHP", "ภาชนะบรรจุ", "นำเข้า", "เลขสารบบ", "สถานที่ผลิตอาหาร",
    "รับฟังความคิดเห็น", "รับฟังความเห็น", "อบรมผู้ประกอบการ", "มาตรฐานอาหาร",
]
EXCLUDE = ["รับสมัครงาน", "จัดซื้อ", "จัดจ้าง", "เครื่องสำอาง", "เครื่องมือแพทย์",
           "กัญชา", "กระท่อม", "แอลกอฮอล์", "สุรา"]
SOFT = ["ขอเชิญ", "ข้อคิดเห็น", "แสดงความคิดเห็น", "ร่าง", "รับฟังความคิดเห็น", "รับฟังความเห็น", "อบรม", "สัมมนา", "ประชุม", "เสวนา"]
HARD = ["ประกาศ", "กฎหมาย", "มีผลบังคับ", "ฉบับที่", "พ.ร.บ.", "ข้อกำหนด", "ระเบียบ"]

THAI_MONTHS = ["ม.ค.", "ก.พ.", "มี.ค.", "เม.ย.", "พ.ค.", "มิ.ย.", "ก.ค.", "ส.ค.", "ก.ย.", "ต.ค.", "พ.ย.", "ธ.ค."]
THAI_DAYS = ["จันทร์", "อังคาร", "พุธ", "พฤหัสบดี", "ศุกร์", "เสาร์", "อาทิตย์"]
DATE_RE = re.compile(
    r"(\d{1,2}\s*(?:ม\.ค\.|ก\.พ\.|มี\.ค\.|เม\.ย\.|พ\.ค\.|มิ\.ย\.|ก\.ค\.|ส\.ค\.|ก\.ย\.|ต\.ค\.|พ\.ย\.|ธ\.ค\."
    r"|มกราคม|กุมภาพันธ์|มีนาคม|เมษายน|พฤษภาคม|มิถุนายน|กรกฎาคม|สิงหาคม|กันยายน|ตุลาคม|พฤศจิกายน|ธันวาคม)"
    r"\s*\d{2,4}|\d{1,2}/\d{1,2}/\d{2,4}|\d{4}-\d{2}-\d{2})"
)
LINK_RE = re.compile(r"<a\b([^>]*)>(.*?)</a>", re.S | re.I)
HREF_RE = re.compile(r'href\s*=\s*["\']([^"\']+)["\']', re.I)
ITEM_PATH = re.compile(r"^/(press-release|consumer-alertnews)/[^/?#]+/?$")


def now_bkk():
    return datetime.now(ZoneInfo("Asia/Bangkok"))


def strip_tags(s):
    s = re.sub(r"<(script|style)\b.*?</\1>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    return re.sub(r"\s+", " ", htmllib.unescape(s)).strip()


def fetch(url, tries=3):
    last = "unknown"
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA,
                "Accept": "text/html,application/xhtml+xml",
                "Accept-Language": "th-TH,th;q=0.9,en;q=0.8",
            })
            with urllib.request.urlopen(req, timeout=30) as r:
                body = r.read().decode("utf-8", errors="replace")
                status = r.status
        except urllib.error.HTTPError as e:
            status = e.code
            body = e.read().decode("utf-8", errors="replace") if e.fp else ""
        except Exception as e:  # network / timeout
            last = f"network error: {type(e).__name__}: {e}"
            time.sleep(3)
            continue
        if status == 200 and "Access Violation" not in body[:2000] and "has been suspended" not in body[:2000]:
            return body, None
        last = f"HTTP {status}" + (" (ถูก WAF บล็อก)" if "Access Violation" in body or "suspended" in body else "")
        time.sleep(3)
    return None, last


def split_title_date(t):
    """เว็บ อย. ใส่วันที่ไว้ในชื่อ เช่น 'NEW 25 พ.ย. 69 เรื่อง...' หรือ '... 23 มิ.ย. 2566 ดูเนื้อหา →'"""
    t = t.replace("\u200b", "").strip()
    t = re.sub(r"^NEW\s+", "", t)
    t = re.sub(r"\s*ดูเนื้อหา\s*[→>]*\s*$", "", t).strip()
    m = DATE_RE.match(t)
    if m:
        return t[m.end():].strip(), m.group(1)
    ms = list(DATE_RE.finditer(t))
    if ms and ms[-1].end() == len(t):
        return t[:ms[-1].start()].strip(), ms[-1].group(1)
    return t, ""


def parse_items(page_html):
    items, seen = [], set()
    for m in LINK_RE.finditer(page_html):
        hm = HREF_RE.search(m.group(1))
        if not hm:
            continue
        href = htmllib.unescape(hm.group(1)).strip()
        path = re.sub(r"^https?://food\.fda\.moph\.go\.th", "", href)
        if "?" in path or "#" in path or "category" in path or not ITEM_PATH.match(path):
            continue
        url = BASE + path
        if url in seen:
            continue
        inner = m.group(2)
        title = strip_tags(inner)
        if not title:
            am = re.search(r'(?:alt|title)\s*=\s*["\']([^"\']+)["\']', m.group(1) + inner, re.I)
            title = htmllib.unescape(am.group(1)).strip() if am else ""
        if len(title) < 6:  # ลิงก์ปุ่ม/ไอคอน ไม่ใช่ชื่อเรื่อง
            continue
        before = strip_tags(page_html[max(0, m.start() - 400):m.start()])
        after = strip_tags(page_html[m.end():m.end() + 400])
        title, title_date = split_title_date(title)
        da, db = DATE_RE.search(after), list(DATE_RE.finditer(before))
        # เลือกวันที่ที่อยู่ใกล้ลิงก์ที่สุด (ก่อนหรือหลังชื่อเรื่อง)
        cands = []
        if da:
            cands.append((da.start(), da.group(1)))
        if db:
            cands.append((len(before) - db[-1].end(), db[-1].group(1)))
        date_text = title_date or (min(cands)[1] if cands else "")
        seen.add(url)
        items.append({"url": url, "title": title[:300], "date": date_text})
        if len(items) >= MAX_LINKS_PER_PAGE:
            break
    return items


def classify(title):
    """คืน '🔴' / '🟡' / None (ไม่เกี่ยวข้อง)"""
    if any(x in title for x in EXCLUDE):
        return None
    relevant = TEA_STANDALONE.search(title) or any(k.lower() in title.lower() for k in KEYWORDS)
    if not relevant:
        return None
    if any(s in title for s in SOFT):
        return "🟡"
    if any(h in title for h in HARD):
        return "🔴"
    return "🟡"


def load_state():
    try:
        with open(STATE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return None


def save_state(state):
    os.makedirs(os.path.dirname(STATE_FILE), exist_ok=True)
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1, sort_keys=True)


def slack_escape(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def post_slack(text):
    url = os.environ.get("SLACK_WEBHOOK_URL", "").strip()
    if not url:
        raise SystemExit("ไม่มี SLACK_WEBHOOK_URL (ตั้งใน Settings > Secrets and variables > Actions)")
    data = json.dumps({"text": text}).encode("utf-8")
    for i in range(2):
        try:
            req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=30) as r:
                if r.status == 200:
                    return
        except Exception as e:
            print(f"Slack post failed ({type(e).__name__}: {e})", file=sys.stderr)
            time.sleep(3)
    raise SystemExit("โพสต์ Slack ไม่สำเร็จ")


def header(t):
    d = f"{THAI_DAYS[t.weekday()]} {t.day} {THAI_MONTHS[t.month - 1]} {t.year + 543}"
    return (f"🤖 *BOT แจ้งเตือนข่าวสารภาครัฐ*\n"
            f"🏛️ *อย. Update | {d} · เช็คเมื่อ {t:%H:%M} น.*")


def item_block(it, section):
    lines = [f"*{slack_escape(it['title'])}*",
             f"• หน่วยงาน: อย. – กองอาหาร ({section})" + (f" · {it['date']}" if it["date"] else ""),
             f"• 🔗 <{it['url']}|เปิดอ่านประกาศ>"]
    return "\n".join(lines)


def main():
    mode = os.environ.get("MODE", "live").strip().lower()
    t = now_bkk()
    summary = [f"# gov-alert ({mode}) {t:%Y-%m-%d %H:%M} ICT\n"]
    all_items, errors = [], []

    for section, url in PAGES:
        body, err = fetch(url)
        if err:
            errors.append(f"{section}: {err}")
            summary.append(f"- ❌ {section}: {err}")
            continue
        items = parse_items(body)
        for it in items:
            it["section"] = section
        all_items.extend(items)
        summary.append(f"- ✅ {section}: ดึงได้ {len(items)} รายการ (html {len(body)} bytes)")
        if mode == "probe" and not items:
            for am in list(LINK_RE.finditer(body))[:40]:
                hm = HREF_RE.search(am.group(1))
                if hm:
                    summary.append(f"    · a: {hm.group(1)[:90]} | {strip_tags(am.group(2))[:50]}")
        if mode == "probe":
            for it in items[:6]:
                summary.append(f"    - {it['date'] or '(ไม่พบวันที่)'} | {classify(it['title']) or '–'} | {it['title'][:80]} | {it['url']}")

    out = "\n".join(summary)
    print(out)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(out + "\n")

    if mode == "probe":
        return 1 if len(errors) == len(PAGES) else 0

    if len(errors) == len(PAGES):  # เข้าเว็บไม่ได้เลย
        post_slack(f"{header(t)}\n⚠️ วันนี้เปิดเว็บ อย. จากระบบอัตโนมัติไม่ได้ ({errors[0]}) — ข้อมูล อย. วันนี้ดูจากข้อความก่อนหน้าแทน")
        return 1

    state = load_state()
    first_run = state is None
    state = state or {}
    stamp = t.strftime("%Y-%m-%d")
    new_items = [it for it in all_items if it["url"] not in state]
    for it in new_items:
        state[it["url"]] = stamp

    if first_run:
        post_slack(f"{header(t)}\n✅ เริ่มทำงานแล้ว — บันทึกรายการปัจจุบัน {len(all_items)} รายการเป็นฐาน "
                   f"ตั้งแต่วันถัดไปจะแจ้งเฉพาะเรื่องใหม่ที่เกี่ยวข้อง")
        save_state(state)
        return 0

    hits = [(classify(it["title"]), it) for it in new_items]
    hits = [(lv, it) for lv, it in hits if lv]
    warn = f"\n⚠️ เช็คไม่ได้บางหน้า: {'; '.join(errors)}" if errors else ""
    if not hits:
        post_slack(f"{header(t)}\n✅ เช็คเว็บ อย. กองอาหารครบแล้ว — *ไม่มีอัปเดตที่เกี่ยวข้อง*{warn}")
    else:
        red = [it for lv, it in hits if lv == "🔴"]
        yel = [it for lv, it in hits if lv == "🟡"]
        parts = [header(t), f"พบเรื่องใหม่ {len(hits)} รายการ (🔴 {len(red)} · 🟡 {len(yel)})"]
        if red:
            parts.append("\n*🔴 กระทบเราโดยตรง*\n" + "\n\n".join(item_block(i, i["section"]) for i in red))
        if yel:
            parts.append("\n*🟡 ควรรู้ / ติดตาม*\n" + "\n\n".join(item_block(i, i["section"]) for i in yel))
        parts.append("\n_คัดจากชื่อเรื่องด้วย keyword อัตโนมัติ · เปิดลิงก์อ่านรายละเอียดก่อนตัดสินใจ_" + warn)
        post_slack("\n".join(parts))
    save_state(state)
    return 0


if __name__ == "__main__":
    sys.exit(main())
