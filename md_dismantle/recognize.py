"""分解画面スクリーンショットからURカードと所持枚数を認識する（PoC）
使い方: python3 recognize.py <screenshot> [--out out/]
判定: イラスト照合（大域特徴で候補抽出→SIFT+RANSACで幾何検証）。
      確信度が閾値未満のカードは「保留」とし、名前を確定しない。
"""
import argparse
import json
import pathlib

import cv2
import numpy as np

from common import ART_BOX, ART_BOX_PENDULUM, global_desc, local_features, normalize_art

ROOT = pathlib.Path(__file__).parent
CARD_ASPECT = 421 / 614
TOPK = 40
MIN_INLIERS = 15        # 幾何検証の最小インライア数
MIN_RATIO = 2.0         # 1位/2位（別カード）のインライア比


class DB:
    def __init__(self):
        z = np.load(ROOT / "cache" / "features.npz")
        self.owner, self.g = z["owner"], z["gdesc"]
        self.kp, self.des, self.off = z["kp"], z["des"], z["off"]
        self.cards = json.loads((ROOT / "cache" / "cards.json").read_text())
        self.bf = cv2.BFMatcher(cv2.NORM_L2)

    def local(self, i):
        a, b = self.off[i], self.off[i + 1]
        return self.kp[a:b], self.des[a:b].astype(np.float32)


def detect_tiles(img):
    """暗い背景上の縦長カード矩形を検出"""
    H = img.shape[0]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    mask = (hsv[..., 2] > 95).astype(np.uint8) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    cnts, _ = cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    tiles = []
    for c in cnts:
        x, y, w, h = cv2.boundingRect(c)
        if not (0.08 * H < h < 0.7 * H):
            continue
        if abs(w / h - CARD_ASPECT) > 0.08:
            continue
        if cv2.contourArea(c) < 0.85 * w * h:
            continue
        tiles.append((x, y, w, h))
    return sorted(tiles, key=lambda t: (round(t[1] / (t[3] * 0.5)), t[0]))


def crop(img, box, rel):
    x, y, w, h = box
    x0, y0, x1, y1 = rel
    return img[int(y + y0 * h):int(y + y1 * h), int(x + x0 * w):int(x + x1 * w)]


def verify(db, q_pts, q_des, idx):
    if q_des is None or len(q_des) < 4:
        return 0
    d_pts, d_des = db.local(idx)
    if len(d_des) < 4:
        return 0
    ms = db.bf.knnMatch(q_des.astype(np.float32), d_des, k=2)
    good = [m for m, n in (p for p in ms if len(p) == 2) if m.distance < 0.75 * n.distance]
    if len(good) < 4:
        return len(good) // 2
    src = q_pts[[m.queryIdx for m in good]]
    dst = d_pts[[m.trainIdx for m in good]]
    M, inl = cv2.estimateAffinePartial2D(src, dst, method=cv2.RANSAC, ransacReprojThreshold=6.0)
    if M is None:
        return 0
    s = np.hypot(M[0, 0], M[0, 1])
    if not 0.5 < s < 2.0:          # 不自然なスケールは棄却
        return 0
    return int(inl.sum())


def identify(db, img, box):
    per_card = {}  # card_idx -> (inliers, gsim, passcode)
    for rel in (ART_BOX, ART_BOX_PENDULUM):
        art = normalize_art(crop(img, box, rel))
        q = global_desc(art)
        sims = db.g @ q
        q_pts, q_des = local_features(art)
        for i in np.argsort(-sims)[:TOPK]:
            ci, pid = db.owner[i]
            inl = verify(db, q_pts, q_des, i)
            cur = per_card.get(int(ci))
            if cur is None or inl > cur[0]:
                per_card[int(ci)] = (inl, float(sims[i]), int(pid))
    ranked = sorted(per_card.items(), key=lambda kv: (-kv[1][0], -kv[1][1]))
    (c1, (i1, s1, p1)), (_, (i2, _, _)) = ranked[0], ranked[1]
    ok = i1 >= MIN_INLIERS and i1 >= MIN_RATIO * max(i2, 1)
    conf = min(1.0, i1 / 40) * min(1.0, (i1 - i2) / max(i1, 1) * 1.5)
    return {"card_idx": c1, "passcode": p1, "inliers": i1, "second": i2,
            "confidence": round(conf, 2), "status": "確定" if ok else "保留"}


_DIGITS = None


def read_count(img, box):
    """カード下部の「x数字」を数字テンプレートで読む（※実画面のフォントで要校正）"""
    global _DIGITS
    x, y, w, h = box
    roi = img[y + h:min(img.shape[0], y + h + int(0.25 * h)), x:x + w]
    if roi.size == 0:
        return None
    g = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    _, b = cv2.threshold(g, 180, 255, cv2.THRESH_BINARY)
    cnts, _ = cv2.findContours(b, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    boxes = sorted([cv2.boundingRect(c) for c in cnts if cv2.boundingRect(c)[3] > 0.04 * h],
                   key=lambda r: r[0])
    if not boxes:
        return None
    if _DIGITS is None:
        _DIGITS = {}
        for d in range(1, 10):
            t = np.zeros((60, 50), np.uint8)
            cv2.putText(t, str(d), (5, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.6, 255, 4)
            ys, xs = np.nonzero(t)
            _DIGITS[d] = cv2.resize(t[ys.min():ys.max() + 1, xs.min():xs.max() + 1], (20, 30))
    bx, by, bw, bh = boxes[-1]          # 最右の塊を数字とみなす（左は「x」）
    glyph = cv2.resize(b[by:by + bh, bx:bx + bw], (20, 30))
    scores = {d: cv2.matchTemplate(glyph, t, cv2.TM_CCOEFF_NORMED)[0, 0] for d, t in _DIGITS.items()}
    d = max(scores, key=scores.get)
    return d if scores[d] > 0.5 else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("image")
    ap.add_argument("--out", default=str(ROOT / "out"))
    a = ap.parse_args()
    out = pathlib.Path(a.out)
    out.mkdir(exist_ok=True)
    db = DB()
    img = cv2.imread(a.image)
    tiles = detect_tiles(img)
    vis = img.copy()
    rows = []
    for n, box in enumerate(tiles, 1):
        r = identify(db, img, box)
        r["count"] = read_count(img, box)
        r["box"] = list(box)
        c = db.cards[r["card_idx"]]
        r["name_ja"] = c["name_ja"] if r["status"] == "確定" else None
        r["candidate"] = f'{c["name_ja"]} / {c["name"]}'
        rows.append(r)
        x, y, w, h = box
        col = (0, 200, 0) if r["status"] == "確定" else (0, 165, 255)
        cv2.rectangle(vis, (x, y), (x + w, y + h), col, 4)
        cv2.putText(vis, f"#{n} {r['inliers']}", (x, y - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.8, col, 2)
    cv2.imwrite(str(out / "annotated.jpg"), vis, [cv2.IMWRITE_JPEG_QUALITY, 85])
    (out / "result.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    print("| # | 判定 | カード名 | 枚数 | inliers(1位/2位) | 確信度 |")
    print("|---|---|---|---|---|---|")
    for n, r in enumerate(rows, 1):
        name = r["name_ja"] or f'（候補: {r["candidate"]}）'
        print(f'| {n} | {r["status"]} | {name} | {r["count"]} | {r["inliers"]}/{r["second"]} | {r["confidence"]} |')


if __name__ == "__main__":
    main()
