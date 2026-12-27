import os
import re
import json
import time
import html
import subprocess
from pathlib import Path
import requests

GRAPH = "https://graph.facebook.com/v21.0"
EP_NUM_RE = re.compile(r"(?:ep(?:isode)?[\s_-]*|part[\s_-]*)(\d+)", re.I)

FOLDER_ID = os.environ.get("GDRIVE_FOLDER_ID", "1fSh04uD0SvmSI8g9vuOUs89wToBkgDDw").strip()
POSTED_PATH = Path("episodes/posted_drive_ids.json")
NOTIFIED_PATH = Path("episodes/notified_drive_ids.json")

IG_USER_ID = os.environ.get("IG_USER_ID", "").strip()
IG_TOKEN = os.environ.get("IG_ACCESS_TOKEN", "").strip()

TG_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
TG_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
UPLOAD_IG = os.environ.get("UPLOAD_IG", "true").lower() in ("1", "true", "yes")


def send_telegram(text, buttons=None):
    if not TG_TOKEN or not TG_CHAT_ID:
        print("[Telegram] Skipped (secrets missing)")
        return
    payload = {
        "chat_id": TG_CHAT_ID,
        "text": text[:3900],
        "disable_web_page_preview": True,
    }
    if buttons:
        payload["reply_markup"] = {"inline_keyboard": buttons}
    try:
        r = requests.post(f"https://api.telegram.org/bot{TG_TOKEN}/sendMessage", json=payload, timeout=20)
        print(f"[Telegram] status={r.status_code}")
    except Exception as e:
        print(f"[Telegram] error: {e}")


def load_json_map(path: Path):
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return {fid: {"name": "", "instagram": True} for fid in data}
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {}


def save_json_map(path: Path, data: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def parse_drive_entries(folder_id: str, include_ep_subfolders: bool = True):
    url = f"https://drive.google.com/embeddedfolderview?id={folder_id}#list"
    r = requests.get(url, timeout=30, headers={"User-Agent": "Mozilla/5.0"})
    if r.status_code != 200:
        raise RuntimeError(f"Drive folder check failed HTTP {r.status_code} (ensure folder is shared 'Anyone with the link')")
    entries, seen = [], set()
    # Extract entries with link href to tell files vs subfolders apart cleanly
    pattern = re.compile(
        r'id="entry-([a-zA-Z0-9_-]+)".*?href="([^"]+)".*?<div class="flip-entry-title">([^<]+)</div>',
        re.S,
    )
    for m in pattern.finditer(r.text):
        fid, href, nm = m.group(1), m.group(2), html.unescape(m.group(3)).strip()
        if fid not in seen:
            seen.add(fid)
            is_folder = "/folders/" in href
            entries.append((fid, nm, is_folder))

    if include_ep_subfolders:
        sub_count = 0
        for fid, nm, is_folder in list(entries):
            if is_folder and EP_NUM_RE.search(nm) and "[old" not in nm.lower():
                sub_count += 1
                if sub_count > 6:
                    break
                try:
                    sub_entries = parse_drive_entries(fid, include_ep_subfolders=False)
                    entries.extend(sub_entries)
                except Exception as e:
                    print(f"[Drive] Subfolder {nm} ({fid}) skipped: {e}")
    return entries


def extract_ep_num(name: str):
    m = EP_NUM_RE.search(name)
    if m:
        return int(m.group(1))
    nums = re.findall(r"\d+", name)
    return int(nums[0]) if nums else 999999


def find_matching_cover(video_name: str, images: list):
    v_ep = extract_ep_num(video_name)
    for fid, nm in images:
        if extract_ep_num(nm) == v_ep and v_ep != 999999:
            return fid, nm
    stem = Path(video_name).stem.lower()
    for fid, nm in images:
        if Path(nm).stem.lower().startswith(stem[:12]):
            return fid, nm
    return None, None


def verify_direct_url(file_id: str, expected_prefix: str = ""):
    dl_url = f"https://drive.google.com/uc?export=download&id={file_id}&confirm=t"
    r = requests.get(dl_url, stream=True, allow_redirects=True, timeout=30)
    ctype = (r.headers.get("Content-Type") or "").lower()
    r.close()
    if "text/html" in ctype:
        raise RuntimeError(f"Drive returned HTML instead of media for {file_id}; check file permissions.")
    return dl_url


def build_caption(file_name: str):
    ep_num = extract_ep_num(file_name)
    stem = Path(file_name).stem
    clean_title = stem.replace("_#Reels", "").replace("_#Shorts", "").replace("#Reels", "").replace("#Shorts", "")
    clean_title = re.sub(r"^2DFunnn[_\s-]*", "", clean_title, flags=re.I)
    clean_title = clean_title.replace("_", " ").strip(" -_")
    prefix = f"Ep {ep_num}: " if ep_num != 999999 and f"ep {ep_num}" not in clean_title.lower() and f"ep{ep_num}" not in clean_title.lower() else ""
    headline = f"🎭 2DFunnn | {prefix}{clean_title}"
    caption = (
        f"{headline}\n\n"
        f"रोज़ाना देसी फैमिली कॉमेडी और बच्चों की मज़ेदार शरारतें! 😄✨\n"
        f"अगले एपिसोड के लिए @2dfunnn को Follow करें और कमेंट में अपनी फेवरेट लाइन लिखें 👇\n\n"
        f"#2DFunnn #DesiComedy #HindiCartoon #FamilyComedy #PuppetComedy #2DAnimation #InstagramReels #ReelsIndia"
    )
    return caption[:2200]


def upload_instagram_reel(video_url: str, caption: str, cover_url: str = None):
    if not IG_USER_ID or not IG_TOKEN:
        raise RuntimeError("Missing IG_USER_ID or IG_ACCESS_TOKEN in GitHub Secrets")
    payload = {
        "media_type": "REELS",
        "video_url": video_url,
        "caption": caption,
        "share_to_feed": "true",
        "access_token": IG_TOKEN,
    }
    if cover_url:
        payload["cover_url"] = cover_url
    r = requests.post(f"{GRAPH}/{IG_USER_ID}/media", data=payload, timeout=60)
    if r.status_code != 200:
        raise RuntimeError(f"IG container creation failed ({r.status_code}): {r.text}")
    creation_id = r.json().get("id")
    if not creation_id:
        raise RuntimeError(f"IG returned no creation_id: {r.text}")
    print(f"[IG] Container created: {creation_id}")

    for attempt in range(1, 37):
        time.sleep(10)
        st = requests.get(
            f"{GRAPH}/{creation_id}",
            params={"fields": "status_code,status", "access_token": IG_TOKEN},
            timeout=30,
        ).json()
        code = st.get("status_code")
        print(f"[IG] Poll {attempt}/36 status_code={code} details={st.get('status')}")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"IG media processing failed ({code}): {st}")
    else:
        raise TimeoutError("IG media processing timed out after 6 minutes")

    pub = requests.post(
        f"{GRAPH}/{IG_USER_ID}/media_publish",
        data={"creation_id": creation_id, "access_token": IG_TOKEN},
        timeout=60,
    )
    if pub.status_code != 200:
        raise RuntimeError(f"IG publish failed ({pub.status_code}): {pub.text}")
    media_id = pub.json().get("id")
    link_resp = requests.get(
        f"{GRAPH}/{media_id}",
        params={"fields": "permalink", "access_token": IG_TOKEN},
        timeout=20,
    ).json()
    return media_id, link_resp.get("permalink", "")


def git_commit_state(message: str):
    subprocess.run(["git", "config", "user.name", "2dfunnn-bot"], check=False)
    subprocess.run(["git", "config", "user.email", "bot@users.noreply.github.com"], check=False)
    subprocess.run(["git", "add", str(POSTED_PATH), str(NOTIFIED_PATH)], check=False)
    diff = subprocess.run(["git", "diff", "--cached", "--quiet"])
    if diff.returncode != 0:
        subprocess.run(["git", "commit", "-m", message], check=True)
        subprocess.run(["git", "push"], check=True)
        print("[Git] State pushed.")


def main():
    if not UPLOAD_IG:
        print("[2DFunnn] UPLOAD_IG=false -> skipping.")
        return

    if not IG_USER_ID or not IG_TOKEN:
        msg = (
            "⚠️ 2DFunnn (@2dfunnn) Instagram Secrets अभी GitHub पर सेव नहीं हैं।\n"
            "कृपया पहले @2dfunnn Instagram को Facebook Page से लिंक करके IG_USER_ID और IG_ACCESS_TOKEN सेव करें।"
        )
        print(msg)
        send_telegram(msg, buttons=[[{"text": "📊 स्टेटस चेक करो", "callback_data": "status:all"}]])
        return

    entries = parse_drive_entries(FOLDER_ID, include_ep_subfolders=True)
    mp4s = [(fid, nm) for fid, nm, is_f in entries if not is_f and nm.lower().endswith(".mp4") and "[old" not in nm.lower()]
    imgs = [(fid, nm) for fid, nm, is_f in entries if not is_f and nm.lower().endswith((".png", ".jpg", ".jpeg")) and "[old" not in nm.lower()]
    mp4s.sort(key=lambda x: (extract_ep_num(x[1]), x[1]))

    posted = load_json_map(POSTED_PATH)
    notified = load_json_map(NOTIFIED_PATH)

    next_ep = None
    for fid, nm in mp4s:
        st = posted.get(fid, {})
        if not st.get("instagram"):
            next_ep = (fid, nm)
            break

    if not next_ep:
        msg = "ℹ️ 2DFunnn (@2dfunnn): अभी Google Drive में कोई नया अनपोस्टेड MP4 वीडियो नहीं मिला। Gemini से नया एपिसोड आते ही नीचे बटन से पोस्ट हो जाएगा!"
        print(msg)
        send_telegram(
            msg,
            buttons=[
                [{"text": "🎭 दोबारा 2DFunnn IG चेक/पोस्ट करो", "callback_data": "post:fun:ig"}],
                [{"text": "📊 सभी का स्टेटस चेक करो", "callback_data": "status:all"}],
            ],
        )
        return

    vid_id, vid_name = next_ep
    cover_id, cover_name = find_matching_cover(vid_name, imgs)
    print(f"[2DFunnn] Publishing {vid_name} ({vid_id}), cover={cover_name} ({cover_id})")

    try:
        video_url = verify_direct_url(vid_id)
        cover_url = verify_direct_url(cover_id) if cover_id else None
        caption = build_caption(vid_name)
        media_id, permalink = upload_instagram_reel(video_url, caption, cover_url=cover_url)

        posted[vid_id] = {
            "name": vid_name,
            "instagram": media_id,
            "permalink": permalink,
        }
        notified[vid_id] = {"name": vid_name, "handled": True}
        save_json_map(POSTED_PATH, posted)
        save_json_map(NOTIFIED_PATH, notified)
        git_commit_state(f"Mark {vid_name} posted on @2dfunnn [skip ci]")

        send_telegram(
            f"✅ 2DFunnn (@2dfunnn) Instagram Reel LIVE हो गई!\n"
            f"🎞️ एपिसोड: {vid_name}\n"
            f"📸 लिंक: {permalink or f'Media ID {media_id}'}",
            buttons=[[{"text": "📊 सभी चैनल्स का स्टेटस देखें", "callback_data": "status:all"}]],
        )
    except Exception as e:
        err_msg = f"❌ 2DFunnn (@2dfunnn) Instagram अपलोड फेल!\n🎞️ {vid_name}\n⚠️ कारण: {e}"
        print(err_msg)
        send_telegram(
            err_msg,
            buttons=[
                [{"text": "🔁 1-टैप में फिर पोस्ट करो (@2dfunnn)", "callback_data": "post:fun:ig"}],
                [{"text": "📊 स्टेटस चेक करो", "callback_data": "status:all"}],
            ],
        )
        raise


if __name__ == "__main__":
    main()
