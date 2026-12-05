"""合成画像の正解と認識結果を突き合わせる"""
import json
import pathlib
import sys

ROOT = pathlib.Path(__file__).parent
cards = json.loads((ROOT / "cache" / "cards.json").read_text())
pid2ja = {p: c["name_ja"] for c in cards for p in c["art_ids"]}
truth = json.loads(pathlib.Path(sys.argv[1]).read_text())
res = json.loads(pathlib.Path(sys.argv[2]).read_text())
ok = wrong = hold = hold_ok = cnt_ok = 0
def match(t):
    x, y, w, h = t["box"]
    for r in res:
        rx, ry, rw, rh = r["box"]
        if abs(rx + rw / 2 - x - w / 2) < w / 3 and abs(ry + rh / 2 - y - h / 2) < h / 3:
            return r
    return None


miss = 0
for t in truth:
    r = match(t)
    if r is None:
        miss += 1
        continue
    exp = pid2ja.get(t["pid"])
    if r["status"] == "保留":
        hold += 1
        hold_ok += exp is None
    elif r["name_ja"] == exp:
        ok += 1
    else:
        wrong += 1
        print("誤認識:", exp, "->", r["name_ja"])
    cnt_ok += r["count"] == t["count"]
print(f"検出 {len(truth) - miss}/{len(truth)} (余分 {len(res) - len(truth) + miss}) | 正解確定 {ok} | 誤確定 {wrong} | 保留 {hold}(うちDB外 {hold_ok}) | 枚数正解 {cnt_ok}")
