# MD UR分解候補判定ツール（PoC）

分解画面のスクリーンショットからURカードをイラスト照合で特定し、所持枚数を読む。
ゲーム内部データへのアクセス・分解操作の自動化は行わない。

## 1. 調査結果

### クラウド実行環境（iPhoneのみ前提）
| 方式 | 可否 | 評価 |
|---|---|---|
| Claude Code on the web（このリポジトリ） | ◯ 動作確認済 | Python+OpenCV可。コンテナは揮発するがDB再構築は約1分。ネットワーク許可リストに下記4ホストが必要 |
| GitHub Actions | ◯ | スクショをpush→自動判定→結果をコミット。Claudeなしで完結。privateリポは月2,000分無料枠 |
| Google Colab（Safari） | △ | 動くが毎回手動アップロード・セッション切れが面倒 |
| iPhoneローカル（Pyto） | △ | OpenCV同梱だが有料・保守状況に依存。Pythonista/a-ShellはOpenCV非対応 |

推奨: 当面は **Claude Code on the web**、定常運用は **iOSショートカット＋GitHub Actions**。

### カード画像・データ取得元
| 用途 | 取得元 | 備考 |
|---|---|---|
| UR一覧・日本語名・MD内ID | Master Duel Meta `api/v1/cards?rarity=UR` | 非公式・仕様非公開。`name_ja`,`rarity`,`gameId`,`ocgBanStatus` を含む。UR 1,763枚（2026-12時点） |
| 採用実績 | Master Duel Meta `api/v1/top-decks` | 上位デッキのカード・枚数。推奨度算出に使用予定 |
| イラスト画像 | YGOPRODeck `images.ygoprodeck.com/images/cards_cropped/<passcode>.jpg` | 自前保存が規約上の条件（ホットリンク禁止）、20req/s制限 |
| passcode/汎用性補助 | YGOPRODeck `api/v7/cardinfo.php?misc=yes` | `md_rarity`,`staple`,`konami_id` |
| 日本語名の予備 | db.ygoresources.com | konami_id→各言語名 |
| 公式DB | db.yugioh-card.com | スクレイピングは避ける（未使用） |

注意: YGOPRODeckはTCG版イラスト。OCG/日本版MDと絵柄が異なるカード（修正絵）は照合失敗→**保留**になる想定（誤確定にはならない）。

### スクリーンショットの受け渡し
1. **GitHubアプリ/Safariで `md_dismantle/inbox/` にアップロード** → Claude Codeセッションで `git pull` して実行（最も簡単）
2. **iOSショートカット**: 共有シート→Base64→GitHub Contents API(PUT)で `inbox/` に保存 → Actionsで判定 → 結果Markdownをコミット（要PAT、ショートカット内に保存）
3. Claudeアプリのチャットに画像添付: 目視は可能だが、ファイルとして処理できる保証がないため非推奨

## 2. 実証実験（合成スクリーンショット）

実スクショ未入手のため、YGOPRODeckの枠付きカード画像で分解画面風の画像を合成して検証。
（DBはイラストのみ→枠・文字混入、縮小、JPEG q55、彩度/ガンマ変化、半透明UI被り、DB外SRカード2枚）

| カード表示幅 | 検出 | 正解確定 | 誤確定 | 保留 | 枚数正解 |
|---|---|---|---|---|---|
| 188px | 20/20 | 18 | 0 | 2（DB外2） | 20 |
| 140px | 20/20 | 18 | 0 | 2（DB外2） | 20 |
| 110px | 20/20 | 18 | 0 | 2（DB外2） | 20 |
| 85px | 19/20 | 15 | 0 | 4（DB外2） | 16 |
| 65px | 2/20 | 1 | 0 | 1 | 0 |

- イラスト照合: 大域特徴（縮小Lab+HSVヒストグラム）で上位40候補→SIFT+RANSAC幾何検証。1位inliers≥15かつ2位の2倍以上で確定、それ以外は保留
- 20枚の処理時間 約4.5秒
- **限界**: 枚数読取りはOpenCVフォントのテンプレートで、合成画像と同じフォントのため評価が甘い。実画面のフォントで要校正。カード検出も実UIで要調整

## 3. 使い方
```
pip install -r requirements.txt
python3 build_db.py                 # cache/ にDB構築（約1分）
python3 recognize.py <スクショ>      # 結果表 + out/annotated.jpg, out/result.json
python3 make_synthetic.py [幅px] [JPEG品質] [名前]   # 合成テスト画像
python3 eval_synthetic.py out/<名前>_truth.json out/result.json
```

## 4. 次の段階
1. 実スクショ1枚でカード検出・枚数読取りを校正
2. 推奨度（5段階）: 採用率（top-decks直近期間）・汎用性（採用デッキタイプ数, 手札誘発/汎用指定）・将来性（制限状況, 新規収録時期）からスコア化し、推奨残存枚数と理由を出力
3. iOSショートカット＋GitHub Actionsの自動化
