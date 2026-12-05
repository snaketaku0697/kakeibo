"""URカードDB構築
- Master Duel Meta API: UR一覧, 日本語名, 採用デッキ
- YGOPRODeck: イラスト（cropped）画像
出力: cache/cards.json, cache/art/<passcode>.jpg, cache/features.npz
"""
import json
import pathlib
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import cv2
import numpy as np
import requests

from common import global_desc, local_features, normalize_art

ROOT = pathlib.Path(__file__).parent / "cache"
ART = ROOT / "art"
UA = {"User-Agent": "md-dismantle-poc/0.1"}
S = requests.Session()
S.headers.update(UA)


def fetch_ur_list():
    r = S.get("https://www.masterduelmeta.com/api/v1/cards",
              params={"rarity": "UR", "limit": 5000}, timeout=120)
    r.raise_for_status()
    cards = []
    for c in r.json():
        cards.append({
            "name": c["name"],
            "name_ja": c.get("name_ja"),
            "passcode": int(c["konamiID"]) if str(c.get("konamiID", "")).isdigit() else None,
            "game_id": c.get("gameId"),
            "pendulum": "Pendulum" in (c.get("monsterType") or []),
            "mdm_id": c["_id"],
        })
    return cards


def resolve_passcodes(cards):
    """MDMのkonamiIDが別絵柄のことがあるため、YGOPRODeckで全絵柄のpasscodeを取得"""
    r = S.get("https://db.ygoprodeck.com/api/v7/cardinfo.php",
              params={"misc": "yes"}, timeout=300)
    r.raise_for_status()
    by_name, by_kid = {}, {}
    for d in r.json()["data"]:
        ids = [im["id"] for im in d.get("card_images", [])]
        by_name[d["name"].lower()] = ids
        for m in d.get("misc_info", []):
            if m.get("konami_id"):
                by_kid[str(m["konami_id"])] = ids
    for c in cards:
        ids = by_kid.get(str(c["game_id"])) or by_name.get(c["name"].lower()) or []
        if not ids and c["passcode"]:
            ids = [c["passcode"]]
        c["art_ids"] = ids
    return cards


def download(pid):
    p = ART / f"{pid}.jpg"
    if p.exists():
        return pid, True
    url = f"https://images.ygoprodeck.com/images/cards_cropped/{pid}.jpg"
    for i in range(3):
        try:
            r = S.get(url, timeout=30)
            if r.status_code == 200:
                img = cv2.imdecode(np.frombuffer(r.content, np.uint8), cv2.IMREAD_COLOR)
                h, w = img.shape[:2]
                sc = 320 / max(h, w)
                img = cv2.resize(img, (int(w * sc), int(h * sc)), interpolation=cv2.INTER_AREA)
                cv2.imwrite(str(p), img, [cv2.IMWRITE_JPEG_QUALITY, 92])
                return pid, True
            return pid, False
        except requests.RequestException:
            time.sleep(1 + i)
    return pid, False


def main():
    ART.mkdir(parents=True, exist_ok=True)
    cards = resolve_passcodes(fetch_ur_list())
    (ROOT / "cards.json").write_text(json.dumps(cards, ensure_ascii=False, indent=1))
    pids = sorted({p for c in cards for p in c["art_ids"]})
    print(f"UR cards: {len(cards)}, artworks: {len(pids)}", file=sys.stderr)
    with ThreadPoolExecutor(8) as ex:  # YGOPRODeckのレート制限(20req/s)未満
        ok = sum(1 for _, s in ex.map(download, pids) if s)
    print(f"downloaded: {ok}/{len(pids)}", file=sys.stderr)

    owner, gdesc, kp_idx, kps, dess = [], [], [], [], []
    pid2card = {p: i for i, c in enumerate(cards) for p in c["art_ids"]}
    for pid in pids:
        img = cv2.imread(str(ART / f"{pid}.jpg"))
        if img is None:
            continue
        art = normalize_art(img)
        pts, des = local_features(art)
        owner.append((pid2card[pid], pid))
        gdesc.append(global_desc(art))
        kps.append(pts)
        dess.append(des if des is not None else np.zeros((0, 128), np.float16))
    off = np.cumsum([0] + [len(k) for k in kps])
    np.savez_compressed(ROOT / "features.npz",
                        owner=np.array(owner), gdesc=np.stack(gdesc),
                        kp=np.concatenate(kps), des=np.concatenate(dess), off=off)
    print("features saved", file=sys.stderr)


if __name__ == "__main__":
    main()
