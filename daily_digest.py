import os
import re
import html
import json
from datetime import datetime, timezone, timedelta
from pathlib import Path
import requests

GRAPH = "https://graph.facebook.com/v21.0"
IST = timezone(timedelta(hours=5, minutes=30))
EP_NUM_RE = re.compile(r"(?:ep(?:isode)?[\s_-]*|part[\s_-]*)(\d+)", re.I)

SERIES_NAME = os.environ.get("SERIES_NAME", "2DFunnn")
FOLDER_ID = os.environ.get("GDRIVE_FOLDER_ID", "1fSh04uD0SvmSI8g9vuOUs89wToBkgDDw").strip()
POSTED_PATH = Path("episodes/posted_drive_ids.json")
IG_USER_ID = os.environ.get("IG_USER_ID", "").strip()
IG_TOKEN = os.environ.get("IG_ACCESS_TOKEN", "").strip()
TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TG_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()

ALL_CHANNELS = [
    {
        "label": "⚡ ASTRA-VERSE",
        "repo": "sigmaaawolf/youtubepupetautomation",
        "folder": "1gzPMRdyAOhMtC-pNDHHGAp_PNu_gX3zZ",
        "platforms": ("youtube", "facebook", "instagram"),
        "scan_sub": False,
    },
    {
        "label": "🏹 Neo-Kosala",
        "repo": "ak47-me/neo-kosala-automation",
        "folder": "1v5oYtTwZTeByUpusmrUECNvuZrIe-M_P",
        "platforms": ("facebook", "instagram"),
        "scan_sub": False,
    },
    {
        "label": "🎭 2DFunnn",
        "repo": "sigmaaawolf/2d-fun-automation",
        "folder": "1fSh04uD0SvmSI8g9vuOUs89wToBkgDDw",
        "platforms": ("instagram",),
        "scan_sub": True,
    },
]


def scan_mp4s(folder_id: str, include_sub: bool = True):
    r = requests.get(f"https://drive.google.com/embeddedfolderview?id={folder_id}#list", timeout=20, headers={"User-Agent": "Mozilla/5.0"})
    if r.status_code != 200:
        return None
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
            mp4s.append((fid, nm))
    for sid in subs[:6]:
        sub_items = scan_mp4s(sid, include_sub=False) or []
        mp4s.extend(sub_items)
    return mp4s


def count_pending_drive():
    if not FOLDER_ID:
        return 0, 0
    mp4s = scan_mp4s(FOLDER_ID, include_sub=True)
    if mp4s is None:
        return -1, 0
    posted = {}
    if POSTED_PATH.exists():
        try:
            d = json.loads(POSTED_PATH.read_text(encoding="utf-8"))
            if isinstance(d, dict):
                posted = {k: bool(v.get("instagram")) for k, v in d.items()}
        except Exception:
            pass
    pend = [fid for fid, _ in mp4s if not posted.get(fid)]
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


def extract_ep_sort_key(name: str):
    m = EP_NUM_RE.search(name or "")
    return int(m.group(1)) if m else 0


def summarize_channel_confirmation(cfg: dict, today_ist: str):
    """Fetch posted state + today's IST commits + Drive queue for one channel."""
    posted_url = f"https://raw.githubusercontent.com/{cfg['repo']}/main/episodes/posted_drive_ids.json"
    posted = {}
    try:
        r = requests.get(posted_url, timeout=15)
        if r.status_code == 200:
            raw = r.json()
            if isinstance(raw, dict):
                posted = raw
    except Exception:
        pass

    today_msgs = []
    try:
        cr = requests.get(f"https://api.github.com/repos/{cfg['repo']}/commits?per_page=10", timeout=15)
        if cr.status_code == 200:
            for c in cr.json():
                msg = (c.get("commit") or {}).get("message", "").splitlines()[0]
                dt_iso = ((c.get("commit") or {}).get("committer") or {}).get("date", "")
                if dt_iso:
                    dt_ist = datetime.fromisoformat(dt_iso.replace("Z", "+00:00")).astimezone(IST).strftime("%Y-%m-%d")
                    if dt_ist == today_ist and any(w in msg.lower() for w in ("mark", "post", "publish")):
                        today_msgs.append(msg.replace("[skip ci]", "").strip())
    except Exception:
        pass

    mp4s = scan_mp4s(cfg["folder"], include_sub=cfg["scan_sub"])
    pending_names = []
    if mp4s is not None:
        for fid, nm in mp4s:
            st = posted.get(fid) or {}
            if any(not st.get(p) for p in cfg["platforms"]):
                pending_names.append(nm)

    latest_name = "कोई नहीं"
    latest_badges = ""
    if posted:
        entries = list(posted.values())
        entries.sort(key=lambda e: extract_ep_sort_key(e.get("name", "")))
        last = entries[-1]
        latest_name = last.get("name") or "Posted"
        short_map = {"youtube": "YT", "facebook": "FB", "instagram": "IG"}
        latest_badges = " ".join(f"{short_map[p]}:{'✅' if last.get(p) else '⏳'}" for p in cfg["platforms"])

    today_str = ", ".join(today_msgs[:2]) if today_msgs else f"आख़िरी: {latest_name} ({latest_badges})"
    pend_str = f"पेंडिंग: {len(pending_names)}" if mp4s is not None else "Drive चेक नहीं हुआ"
    return f"• {cfg['label']}: {today_str} | {pend_str}", len(pending_names)


def build_three_channel_summary():
    today_ist = datetime.now(IST).strftime("%Y-%m-%d")
    lines = []
    total_pending = 0
    for cfg in ALL_CHANNELS:
        line, pend = summarize_channel_confirmation(cfg, today_ist)
        lines.append(line)
        total_pending += pend
    verdict = "✅ सभी चैनलों की आज की पोस्टिंग कन्फर्म है!" if total_pending == 0 else f"ℹ️ कुल {total_pending} वीडियो अभी पेंडिंग हैं (ऊपर देखें)।"
    return f"🗓️ डेली कन्फर्मेशन सारांश ({today_ist}):\n" + "\n".join(lines) + f"\n\n{verdict}"


def main():
    total_drive, pend_drive = count_pending_drive()
    ig_line, ig_cmts = fetch_ig_stats_and_comments()
    cmt_block = "\n".join(ig_cmts[:6]) if ig_cmts else "• अभी कोई नया कमेंट नहीं आया।"
    drive_str = "फ़ोल्डर अभी Private है" if total_drive < 0 else f"कुल {total_drive} वीडियो | पेंडिंग: {pend_drive}"
    all_summary = build_three_channel_summary()

    text = (
        f"📊 डेली एनालिटिक्स व कमेंट रिपोर्ट — 🎭 {SERIES_NAME}\n\n"
        f"{ig_line}\n"
        f"📂 Drive: {drive_str}\n\n"
        f"{all_summary}\n\n"
        f"💬 ताज़ा कमेंट्स:\n{cmt_block}"
    )
    print(text)
    if TG_TOKEN and TG_CHAT_ID:
        btns = [
            [
                {"text": "🎭 2DFunnn IG पोस्ट", "callback_data": "post:fun:ig"},
                {"text": "🔍 नया वीडियो स्कैन", "callback_data": "scan:all"},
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
