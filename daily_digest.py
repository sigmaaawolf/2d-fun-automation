import os
import re
import html
import json
from pathlib import Path
import requests

GRAPH = "https://graph.facebook.com/v21.0"
EP_NUM_RE = re.compile(r"(?:ep(?:isode)?[\s_-]*|part[\s_-]*)(\d+)", re.I)

SERIES_NAME = os.environ.get("SERIES_NAME", "2DFunnn")
FOLDER_ID = os.environ.get("GDRIVE_FOLDER_ID", "1fSh04uD0SvmSI8g9vuOUs89wToBkgDDw").strip()
POSTED_PATH = Path("episodes/posted_drive_ids.json")
IG_USER_ID = os.environ.get("IG_USER_ID", "").strip()
IG_TOKEN = os.environ.get("IG_ACCESS_TOKEN", "").strip()
TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TG_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()


def scan_mp4s(folder_id: str, include_sub: bool = True):
    r = requests.get(f"https://drive.google.com/embeddedfolderview?id={folder_id}#list", timeout=20, headers={"User-Agent": "Mozilla/5.0"})
    if r.status_code != 200:
        return []
    mp4s, subs, seen = [], [], set()
    pattern = re.compile(
        r'id="entry-([a-zA-Z0-9_-]+)".*?href="([^"]+)".*?<div class="flip-entry-title">([^<]+)</div>',
        re.S,
    )
    for m in pattern.finditer(r.text):
        fid, href, nm = m.group(1), m.group(2), html.unescape(m.group(3)).strip()
        if fid in seen:
            continue
        seen.add(fid)
        if "/folders/" in href:
            if include_sub and EP_NUM_RE.search(nm) and "[old" not in nm.lower():
                subs.append(fid)
        elif nm.lower().endswith(".mp4") and "[old" not in nm.lower():
            mp4s.append(fid)
    for sid in subs[:6]:
        mp4s.extend(scan_mp4s(sid, include_sub=False))
    return mp4s


def count_pending_drive():
    if not FOLDER_ID:
        return 0, 0
    r = requests.get(f"https://drive.google.com/embeddedfolderview?id={FOLDER_ID}#list", timeout=20, headers={"User-Agent": "Mozilla/5.0"})
    if r.status_code != 200:
        return -1, 0
    mp4s = scan_mp4s(FOLDER_ID, include_sub=True)
    posted = {}
    if POSTED_PATH.exists():
        try:
            d = json.loads(POSTED_PATH.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                posted = {k: bool(v.get("instagram")) for k, v in d.items()}
        except Exception:
            pass
    pend = [x for x in mp4s if not posted.get(x)]
    return len(mp4s), len(pend)


def fetch_ig_stats_and_comments():
    if not IG_USER_ID or not IG_TOKEN:
        return "📸 IG (@2dfunnn): टोकन अभी लिंक होना बाकी है", []
    prof = requests.get(
        f"{GRAPH}/{IG_USER_ID}",
        params={"fields": "username,followers_count,media_count", "access_token": IG_TOKEN},
        timeout=20,
    ).json()
    uname = prof.get("username", "2dfunnn")
    fol = prof.get("followers_count", "?")
    mc = prof.get("media_count", "?")
    media = requests.get(
        f"{GRAPH}/{IG_USER_ID}/media",
        params={"fields": "id,caption,like_count,comments_count,permalink,comments.limit(3){username,text}", "limit": 5, "access_token": IG_TOKEN},
        timeout=20,
    ).json().get("data", [])
    likes = sum(m.get("like_count", 0) for m in media)
    cmts_total = sum(m.get("comments_count", 0) for m in media)
    recent_cmts = []
    for m in media:
        for c in (m.get("comments") or {}).get("data", []):
            recent_cmts.append(f"• IG @{c.get('username','user')}: {c.get('text','')[:80]}")
    summary = f"📸 IG (@{uname}): {fol} followers | {mc} posts | ❤️{likes} 💬{cmts_total} (last 5)"
    return summary, recent_cmts[:5]


def main():
    total_drive, pend_drive = count_pending_drive()
    ig_line, ig_cmts = fetch_ig_stats_and_comments()
    cmt_block = "\n".join(ig_cmts[:6]) if ig_cmts else "• अभी कोई नया कमेंट नहीं आया।"
    drive_str = "फ़ोल्डर अभी Private है" if total_drive < 0 else f"कुल {total_drive} वीडियो | पेंडिंग: {pend_drive}"

    text = (
        f"📊 डेली एनालिटिक्स व कमेंट रिपोर्ट — 🎭 {SERIES_NAME}\n\n"
        f"{ig_line}\n"
        f"📂 Drive: {drive_str}\n\n"
        f"💬 ताज़ा कमेंट्स:\n{cmt_block}"
    )
    print(text)
    if TG_TOKEN and TG_CHAT_ID:
        btns = [
            [
                {"text": "🎭 2DFunnn IG पोस्ट", "callback_data": "post:fun:ig"},
                {"text": "📊 स्टेटस", "callback_data": "status:all"},
            ]
        ]
        r = requests.post(
            f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage",
            json={"chat_id": TG_CHAT_ID, "text": text[:3900], "reply_markup": {"inline_keyboard": btns}},
            timeout=20,
        )
        print("Telegram digest HTTP:", r.status_code)


if __name__ == "__main__":
    main()
