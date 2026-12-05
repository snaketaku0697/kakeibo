"""共通処理: アート領域の特徴量計算"""
import cv2
import numpy as np

ART_SIZE = 160          # DB/照合時のアート正規化サイズ
GLOBAL_SIZE = 24        # 大域特徴（縮小Lab画像）のサイズ

# 通常カード枠内のイラスト位置（カード幅/高さに対する比率）
ART_BOX = (0.119, 0.181, 0.881, 0.704)        # x0, y0, x1, y1
# ペンデュラムカード（イラストが横長で上寄り）
ART_BOX_PENDULUM = (0.066, 0.180, 0.934, 0.640)


def center_square(img, frac=0.80):
    """中央の正方形領域を切り出す（ペンデュラム等の縦横比差を吸収）"""
    h, w = img.shape[:2]
    s = int(min(h, w) * frac)
    y0, x0 = (h - s) // 2, (w - s) // 2
    return img[y0:y0 + s, x0:x0 + s]


def normalize_art(img):
    sq = center_square(img)
    return cv2.resize(sq, (ART_SIZE, ART_SIZE), interpolation=cv2.INTER_AREA)


def global_desc(art):
    """縮小Lab画像（明度は平均・分散で正規化）+ HSVヒストグラム"""
    small = cv2.resize(art, (GLOBAL_SIZE, GLOBAL_SIZE), interpolation=cv2.INTER_AREA)
    lab = cv2.cvtColor(small, cv2.COLOR_BGR2LAB).astype(np.float32)
    lab -= lab.reshape(-1, 3).mean(0)
    lab /= lab.reshape(-1, 3).std(0) + 1e-6
    v1 = lab.ravel()
    hsv = cv2.cvtColor(art, cv2.COLOR_BGR2HSV)
    hist = cv2.calcHist([hsv], [0, 1], None, [18, 8], [0, 180, 0, 256]).ravel()
    hist = np.sqrt(hist / (hist.sum() + 1e-6))
    v1 /= np.linalg.norm(v1) + 1e-6
    hist /= np.linalg.norm(hist) + 1e-6
    return np.concatenate([v1 * 0.8, hist * 0.6]).astype(np.float32)


_sift = None


def local_features(art):
    global _sift
    if _sift is None:
        _sift = cv2.SIFT_create(nfeatures=250)
    g = cv2.cvtColor(art, cv2.COLOR_BGR2GRAY)
    g = cv2.createCLAHE(2.0, (4, 4)).apply(g)
    kp, des = _sift.detectAndCompute(g, None)
    if des is not None:
        des = des.astype(np.float16)
    pts = np.float32([k.pt for k in kp]) if kp else np.zeros((0, 2), np.float32)
    return pts, des
