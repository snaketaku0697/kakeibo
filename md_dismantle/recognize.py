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
    """暗い背景上の縦長カード矩形を検出。画面端で切れた行はグリッド間隔から推定（partial）"""
    H = img.shape[0]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    mask = (hsv[..., 2] > 95).astype(np.uint8) * 255
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    # 外周UIとつながる場合があるため全階層を見る
    cnts, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    cand = []
    for c in cnts:
        x, y, w, h = cv2.boundingRect(c)
        if not (0.08 * H < h < 0.7 * H):
            continue
        if abs(w / h - CARD_ASPECT) > 0.08:
            continue
        if cv2.contourArea(c) < 0.85 * w * h:
            continue
        cand.append((x, y, w, h))
    # 入れ子・重複を除去（大きい方を残す）
    cand.sort(key=lambda t: -t[2] * t[3])
    tiles = []
    for t in cand:
        if all(not (abs(t[0] - u[0]) < u[2] * 0.3 and abs(t[1] - u[1]) < u[3] * 0.3) for u in tiles):
            tiles.append(t)
    tiles = [(x, y, w, h, False) for x, y, w, h in tiles]
    # 下端で切れた行を推定
    if len(tiles) >= 2:
        ys = sorted({round(t[1] / 10) * 10 for t in tiles})
        w = int(np.median([t[2] for t in tiles]))
        h = int(np.median([t[3] for t in tiles]))
        dy = int(np.median(np.diff(ys))) if len(ys) >= 2 else int(h * 1.15)
        last = [t for t in tiles if abs(t[1] - max(t[1] for t in tiles)) < h * 0.3]
        ny = int(np.median([t[1] for t in last])) + dy
        if ny + h * 0.55 < H:   # イラスト上半分以上が見えていれば対象
            for t in last:
                if any(abs(u[0] - t[0]) < w * 0.3 and abs(u[1] - ny) < h * 0.3 for u in tiles):
                    continue
                region = mask[ny:min(H, ny + h), t[0]:t[0] + w]
                if region.size and (region > 0).mean() > 0.35:   # 推定位置に実際に何かある
                    tiles.append((t[0], ny, w, h, True))
    return sorted(tiles, key=lambda t: (round(t[1] / (t[3] * 0.5)), t[0]))


def crop(img, box, rel):
    x, y, w, h = box[:4]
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


def _fit(g, size=32):
    """縦横比を保ったまま正方形キャンバスに収める（「1」と「7」等の取り違え防止）"""
    h, w = g.shape[:2]
    sc = (size - 4) / max(h, w)
    r = cv2.resize(g, (max(1, int(w * sc)), max(1, int(h * sc))), interpolation=cv2.INTER_AREA)
    c = np.zeros((size, size), np.uint8)
    y0, x0 = (size - r.shape[0]) // 2, (size - r.shape[1]) // 2
    c[y0:y0 + r.shape[0], x0:x0 + r.shape[1]] = r
    return c


def _digit_templates():
    global _DIGITS
    if _DIGITS is None:
        _DIGITS = {}
        tdir = ROOT / "digits"           # 実画面から切り出した数字（あれば優先）
        for d in range(1, 10):
            f = tdir / f"{d}.png"
            if f.exists():
                t = cv2.imread(str(f), cv2.IMREAD_GRAYSCALE)
            else:
                t = np.zeros((60, 50), np.uint8)
                cv2.putText(t, str(d), (5, 50), cv2.FONT_HERSHEY_SIMPLEX, 1.6, 255, 4)
            ys, xs = np.nonzero(t > 127)
            _DIGITS[d] = _fit(t[ys.min():ys.max() + 1, xs.min():xs.max() + 1])
    return _DIGITS


def _glyph(roi, min_h):
    g = cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY)
    _, b = cv2.threshold(g, 200, 255, cv2.THRESH_BINARY)
    cnts, _ = cv2.findContours(b, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    rs = [cv2.boundingRect(c) for c in cnts]
    rs = [r for r in rs if r[3] > min_h and r[3] > r[2] * 0.9]
    if not rs:
        return None
    bx, by, bw, bh = max(rs, key=lambda r: r[0] + r[2])   # 最右の塊（左の「x」等は除外）
    return _fit(b[by:by + bh, bx:bx + bw])


def read_count(img, box):
    """所持枚数: 1) カード内右下  2) カード直下 の順に数字を探す（※フォントは digits/ で校正）"""
    x, y, w, h, partial = box
    if partial:
        return None
    rois = [img[y + int(0.82 * h):y + h, x + int(0.72 * w):x + w],
            img[y + h:min(img.shape[0], y + h + int(0.25 * h)), x:x + w]]
    for roi in rois:
        if roi.size == 0:
            continue
        glyph = _glyph(roi, 0.06 * h)
        if glyph is None:
            continue
        scores = {d: cv2.matchTemplate(glyph, t, cv2.TM_CCOEFF_NORMED)[0, 0]
                  for d, t in _digit_templates().items()}
        d = max(scores, key=scores.get)
        if scores[d] > 0.5:
            return d
    return None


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
        r["box"] = list(box[:4])
        r["partial"] = box[4]
        c = db.cards[r["card_idx"]]
        r["name_ja"] = c["name_ja"] if r["status"] == "確定" else None
        r["candidate"] = f'{c["name_ja"]} / {c["name"]}'
        rows.append(r)
        x, y, w, h = box[:4]
        col = (0, 200, 0) if r["status"] == "確定" else (0, 165, 255)
        cv2.rectangle(vis, (x, y), (x + w, y + h), col, 4)
        cv2.putText(vis, f"#{n} {r['inliers']}", (x, y - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.8, col, 2)
    cv2.imwrite(str(out / "annotated.jpg"), vis, [cv2.IMWRITE_JPEG_QUALITY, 85])
    (out / "result.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1))
    print("| # | 判定 | カード名 | 枚数 | inliers(1位/2位) | 確信度 |")
    print("|---|---|---|---|---|---|")
    for n, r in enumerate(rows, 1):
        if r["partial"]:
            r["status"] += "(見切れ)"
        name = r["name_ja"] or f'（候補: {r["candidate"]}）'
        print(f'| {n} | {r["status"]} | {name} | {r["count"]} | {r["inliers"]}/{r["second"]} | {r["confidence"]} |')


if __name__ == "__main__":
    main()
