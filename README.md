# gov-alert-bot

BOT แจ้งเตือนข่าวสารภาครัฐของทีม GM (TDFB) — ตอนนี้เช็คเว็บ อย. กองอาหาร แล้วโพสต์เข้า Slack ผ่าน Incoming Webhook

- รันบน GitHub Actions จันทร์–ศุกร์ 08:45 น. (เวลาไทย) ไฟล์ `.github/workflows/gov-alert.yml`
- ตั้ง webhook URL เป็น Secret ชื่อ `SLACK_WEBHOOK_URL` (Settings → Secrets and variables → Actions) **ห้ามเขียน URL ลงไฟล์ใน repo**
- `bot.py` เทียบรายการข่าวกับ `state/seen.json` แล้วแจ้งเฉพาะเรื่องใหม่ที่ตรง keyword
- ทดสอบ: Actions → gov-alert → Run workflow → mode = `probe` (ไม่ส่ง Slack ไม่บันทึก state) ดูผลที่ Job summary
- ใช้งานจริง: mode = `live` (รอบแรกจะบันทึกรายการปัจจุบันเป็นฐาน แล้วแจ้งเฉพาะเรื่องใหม่ในรอบถัดไป)
- แก้ keyword ที่ตัวแปร `KEYWORDS` / `EXCLUDE` ใน `bot.py`
