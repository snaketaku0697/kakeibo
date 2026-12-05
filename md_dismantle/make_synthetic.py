"""実スクショ入手前の検証用: 分解画面風の合成スクリーンショットを生成
- 枠付き全体カード画像（DBはイラストのみ→枠・文字が混ざる条件）
- 縮小・JPEG圧縮・ガンマ/彩度変化・半透明UI被り・DB外(SR)カードを混在
"""
import json
import pathlib
import random

import cv2
import numpy as np
import requests

ROOT = pathlib.Path(__file__).parent
FULL = ROOT / "cache" / "full"
OUT = ROOT / "out"

# (passcode, 所持枚数)  ※ 99999xxx以外は実在passcode
CARDS = [
    (14558127, 3), (23434538, 3), (10045474, 2), (24224830, 3), (27204311, 2),
    (24299458, 1), (25311006, 3), (86066372, 1), (27548199, 1), (89631139, 3),
    (38517737, 2), (46986414, 3), (14532163, 1), (97268402, 2), (59438930, 1),
    (18144507, 1),
    (25629622, 2),      # Abyss Actor - Superstar (ペンデュラム)
    (15693423, 3),   # Evenly Matched (SR: DB外 → 保留が正解)
    (84211599, 2),   # Pot of Prosperity (SR: DB外 → 保留が正解)
    (38517737, 1),   # 半透明UIで覆う（保留 or 正解のどちらも許容）
]


def get_full(pid):
    FULL.mkdir(parents=True, exist_ok=True)
    p = FULL / f"{pid}.jpg"
    if not p.exists():
        r = requests.get(f"https://images.ygoprodeck.com/images/cards/{pid}.jpg", timeout=30)
        r.raise_for_status()
        p.write_bytes(r.content)
    return cv2.imread(str(p))


def main(seed=0, tw=188, quality=72, name="synthetic"):
    random.seed(seed)
    OUT.mkdir(exist_ok=True)
    W, H = 2556, 1179                     # iPhone 横向きスクショ相当
    img = np.zeros((H, W, 3), np.uint8)
    for y in range(H):                     # 暗いグラデーション背景
        img[y] = (40 + y * 30 // H, 28 + y * 20 // H, 22)
    cv2.rectangle(img, (0, 0), (W, 90), (60, 45, 30), -1)
    cv2.putText(img, "DISMANTLE", (60, 62), cv2.FONT_HERSHEY_DUPLEX, 1.6, (230, 230, 230), 2)
    th = int(tw * 614 / 421)
    cols, x0, y0, gx, gy = 10, 230, 140, max(8, tw // 8), 60
    truth = []
    for i, (pid, n) in enumerate(CARDS):
        card = get_full(pid)
        card = cv2.resize(card, (tw, th), interpolation=cv2.INTER_AREA)
        x = x0 + (i % cols) * (tw + gx)
        y = y0 + (i // cols) * (th + gy + 100)
        img[y:y + th, x:x + tw] = card
        # 所持枚数バッジ
        cv2.rectangle(img, (x + tw // 2 - tw // 5, y + th + 6), (x + tw // 2 + tw // 5, y + th + 6 + tw // 5), (20, 20, 20), -1)
        cv2.putText(img, f"x{n}", (x + tw // 2 - tw // 7, y + th + 2 + tw // 6), cv2.FONT_HERSHEY_SIMPLEX, tw / 190, (255, 255, 255), 2)
        truth.append({"pid": pid, "count": n, "box": [x, y, tw, th]})
    # 最後のカードに半透明のUIを被せる
    x, y, w, h = truth[-1]["box"]
    ov = img.copy()
    cv2.rectangle(ov, (x - 10, y + int(0.22 * h)), (x + w + 10, y + int(0.73 * h)), (30, 30, 30), -1)
    img = cv2.addWeighted(ov, 0.55, img, 0.45, 0)
    # 撮影・圧縮劣化
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV).astype(np.float32)
    hsv[..., 1] *= 1.15
    hsv[..., 2] = 255 * (hsv[..., 2] / 255) ** 0.9
    img = cv2.cvtColor(np.clip(hsv, 0, 255).astype(np.uint8), cv2.COLOR_HSV2BGR)
    img = cv2.GaussianBlur(img, (3, 3), 0.6)
    cv2.imwrite(str(OUT / f"{name}.jpg"), img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    (OUT / f"{name}_truth.json").write_text(json.dumps(truth, indent=1))
    print(f"wrote out/{name}.jpg")


if __name__ == "__main__":
    import sys
    a = sys.argv[1:]
    main(tw=int(a[0]) if a else 188, quality=int(a[1]) if len(a) > 1 else 72,
         name=a[2] if len(a) > 2 else "synthetic")
