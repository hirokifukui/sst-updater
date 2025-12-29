# NASA MUR SST 日次自動更新

海面水温（SST）データを NASA MUR から取得し、Supabase にアップロードする自動化システム。

## 概要

- **データソース**: NASA MUR SST (ERDDAP)
- **対象**: 3地点（瀬底、万座、小笠原）
- **自動実行**: 毎日 JST 12:00（GitHub Actions）
- **通知**: Telegram

## 対象地点

| 地点 | site_code | 緯度 | 経度 | MMM閾値 |
|------|-----------|------|------|---------|
| 瀬底 | sesoko | 26.6494 | 127.8536 | 29.0℃ |
| 万座 | manza | 26.5080 | 127.8540 | 29.0℃ |
| 小笠原 | ogasawara | 27.0942 | 142.1919 | 28.5℃ |

## ファイル構成

```
sst/
├── .github/
│   └── workflows/
│       └── daily-update.yml   # GitHub Actions 定義
├── daily_update_sst.py        # メインスクリプト
├── requirements.txt           # Python依存関係
├── README.md
│
├── nasa_mur_sst.py            # 手動取得用（参考）
├── fetch_2025_all_sites.py    # 年間一括取得用
├── upload_2025.py             # 手動アップロード用
└── data/                      # ローカルデータ
```

## 使い方

### 日次更新（差分取得）
```bash
python3 daily_update_sst.py
```
各サイトのDB最新日から3日前までを取得。

### 全期間一括（2002年〜、初回のみ）
```bash
python3 daily_update_sst.py --full
```

### 特定サイトのみ
```bash
python3 daily_update_sst.py --site sesoko
```

### 確認のみ（実行しない）
```bash
python3 daily_update_sst.py --dry-run
```

### 通知なし
```bash
python3 daily_update_sst.py --no-notify
```

## Telegram通知

実行後、以下の形式で通知が届く：

```
🌡️ SST日次更新 (12/29 12:00 JST)
━━━━━━━━━━━━━━━
🌊 瀬底: 23.6℃ (2025-12-27)
🌊 万座: 23.7℃ (2025-12-27)
🌊 小笠原: 23.4℃ (2025-12-27)
━━━━━━━━━━━━━━━
✅ 9件更新 (45秒)
🔥29℃↑ 😊26-28℃ 🌊23-25℃ 🥶22℃↓
```

## 環境変数

| 変数名 | 説明 |
|--------|------|
| `SUPABASE_URL` | Supabase プロジェクトURL |
| `SUPABASE_KEY` | Supabase service_role key（RLSバイパス用） |
| `TELEGRAM_BOT_TOKEN` | Telegram Bot トークン（任意） |
| `TELEGRAM_CHAT_ID` | Telegram チャット ID（任意） |

### ローカル実行時

`~/.zshrc` に設定済みの環境変数を使用。

### GitHub Actions

リポジトリの Settings → Secrets → Actions に登録。

## データベース

### テーブル: `sst_daily`

| カラム | 型 | 説明 |
|--------|-----|------|
| site_code | text | サイトコード（PK） |
| date | date | 日付（PK） |
| sst | float | 海面水温 (°C) |
| source | text | データソース（nasa_mur） |

## NASAデータの遅延

NASA MUR SSTは2-3日遅れで公開されるため、スクリプトは3日前までのデータを取得対象とする。

## GitHub Actions

- **スケジュール**: 毎日 UTC 03:00（= JST 12:00）
- **手動実行**: Actions タブから可能

## 水温基準

| 絵文字 | 水温 | 装備 |
|--------|------|------|
| 🔥 | 29℃+ | 3mm/ラッシュ |
| 😊 | 26-28℃ | 5mm快適 |
| 🌊 | 23-25℃ | 5mm+α |
| 🥶 | 22℃以下 | ドライ検討 |

## 更新履歴

- 2025-12-29: GitHub Actions 自動化スクリプト作成
