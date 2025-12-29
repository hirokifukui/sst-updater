#!/usr/bin/env python3
"""
SST (海水面温度) 日次自動更新スクリプト

NASA MUR SST データを取得し、Supabase sst_daily テーブルにアップロード。
GitHub Actions で毎日 JST 12:00 に実行。

使い方:
  python3 daily_update_sst.py              # 日次更新（差分取得）
  python3 daily_update_sst.py --full       # 全期間一括（2002〜）
  python3 daily_update_sst.py --dry-run    # 確認のみ
  python3 daily_update_sst.py --no-notify  # 通知なし
  python3 daily_update_sst.py --site sesoko  # 特定サイトのみ

環境変数:
  SUPABASE_URL, SUPABASE_KEY
  TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID (任意)
"""

import argparse
import os
import sys
import time
import json
import ssl
import urllib.request
from datetime import datetime, timezone, timedelta

# ========== 設定 ==========
SUPABASE_URL = os.environ.get("SUPABASE_URL", "")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY", "")
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "")

# NASA MUR SST ERDDAP
ERDDAP_URL = "https://coastwatch.pfeg.noaa.gov/erddap/griddap/jplMURSST41.json"

# SSLコンテキスト（証明書検証スキップ）
SSL_CONTEXT = ssl.create_default_context()
SSL_CONTEXT.check_hostname = False
SSL_CONTEXT.verify_mode = ssl.CERT_NONE

# NASAデータの遅延日数（2-3日）
DATA_DELAY_DAYS = 3

# 取得対象サイト
SITES = [
    {"code": "sesoko", "name": "瀬底", "lat": 26.6494, "lon": 127.8536, "mmm": 29.0},
    {"code": "manza", "name": "万座", "lat": 26.5080, "lon": 127.8540, "mmm": 29.0},
    {"code": "ogasawara", "name": "小笠原", "lat": 27.0942, "lon": 142.1919, "mmm": 28.5},
]

# 全期間取得時の開始日
FULL_START_DATE = "2002-06-01"

UTC = timezone.utc
JST = timezone(timedelta(hours=9))

RETRY_COUNT = 3
RETRY_DELAY = 10
TIMEOUT = 120


def check_env():
    """必須環境変数をチェック"""
    missing = []
    if not SUPABASE_URL:
        missing.append("SUPABASE_URL")
    if not SUPABASE_KEY:
        missing.append("SUPABASE_KEY")
    
    if missing:
        print(f"❌ 必須環境変数が未設定: {', '.join(missing)}")
        sys.exit(1)


def send_telegram(message, is_error=False):
    """Telegram通知を送信"""
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print("⚠️ Telegram設定なし（通知スキップ）")
        return False
    
    try:
        import requests
        url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
        resp = requests.post(url, json={
            "chat_id": TELEGRAM_CHAT_ID,
            "text": message,
            "parse_mode": "HTML"
        }, timeout=10)
        return resp.status_code == 200
    except Exception as e:
        print(f"⚠️ Telegram送信失敗: {e}")
        return False


def supabase_request(method, endpoint, data=None, params=None):
    """Supabase REST APIリクエスト"""
    import requests
    
    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json",
    }
    
    url = f"{SUPABASE_URL}/rest/v1/{endpoint}"
    
    if method == "GET":
        resp = requests.get(url, headers=headers, params=params, timeout=30)
    elif method == "POST":
        if "upsert" in endpoint or params and params.get("on_conflict"):
            headers["Prefer"] = "resolution=merge-duplicates"
        resp = requests.post(url, headers=headers, json=data, timeout=60)
    else:
        raise ValueError(f"Unsupported method: {method}")
    
    resp.raise_for_status()
    return resp.json() if resp.text else None


def get_latest_date(site_code):
    """サイトの最新データ日付を取得"""
    try:
        result = supabase_request(
            "GET",
            "sst_daily",
            params={
                "site_code": f"eq.{site_code}",
                "select": "date",
                "order": "date.desc",
                "limit": "1"
            }
        )
        if result:
            return datetime.strptime(result[0]["date"], "%Y-%m-%d").date()
    except Exception as e:
        print(f"  ⚠️ 最新日付取得エラー ({site_code}): {e}")
    return None


def get_latest_sst(site_code):
    """サイトの最新SSTを取得"""
    try:
        result = supabase_request(
            "GET",
            "sst_daily",
            params={
                "site_code": f"eq.{site_code}",
                "select": "date,sst",
                "order": "date.desc",
                "limit": "1"
            }
        )
        if result:
            return result[0]
    except Exception as e:
        print(f"  ⚠️ 最新SST取得エラー ({site_code}): {e}")
    return None


def fetch_sst_period(start_date: str, end_date: str, lat: float, lon: float) -> list[dict]:
    """NASA ERDDAPから指定期間のSSTデータを取得"""
    
    lat_min = lat - 0.01
    lat_max = lat + 0.01
    lon_min = lon - 0.01
    lon_max = lon + 0.01
    
    url = (
        f"{ERDDAP_URL}?"
        f"analysed_sst[({start_date}T09:00:00Z):1:({end_date}T09:00:00Z)]"
        f"[({lat_min}):1:({lat_max})]"
        f"[({lon_min}):1:({lon_max})]"
    )
    
    for attempt in range(RETRY_COUNT):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, timeout=TIMEOUT, context=SSL_CONTEXT) as response:
                data = json.loads(response.read().decode())
            
            units = data.get("table", {}).get("columnUnits", [])
            sst_unit = units[3] if len(units) > 3 else "unknown"
            
            rows = data.get("table", {}).get("rows", [])
            results = []
            
            for row in rows:
                time_str, lat_val, lon_val, sst_value = row
                
                if sst_value is not None:
                    # ケルビン→摂氏変換
                    if sst_unit == "K" or sst_value > 100:
                        sst_celsius = sst_value - 273.15
                    else:
                        sst_celsius = sst_value
                    
                    # 異常値フィルタ
                    if 15.0 <= sst_celsius <= 35.0:
                        date_str = time_str[:10]
                        results.append({
                            "date": date_str,
                            "sst": round(sst_celsius, 2)
                        })
            
            # 同一日付を平均化
            daily_data = {}
            for r in results:
                d = r["date"]
                if d not in daily_data:
                    daily_data[d] = []
                daily_data[d].append(r["sst"])
            
            averaged = []
            for d, ssts in sorted(daily_data.items()):
                avg_sst = round(sum(ssts) / len(ssts), 2)
                averaged.append({"date": d, "sst": avg_sst})
            
            return averaged
            
        except Exception as e:
            if attempt < RETRY_COUNT - 1:
                print(f"  (retry {attempt+1}: {e})", end="", flush=True)
                time.sleep(RETRY_DELAY)
            else:
                print(f"  [ERROR: {e}]")
                raise
    
    return []


def upload_sst_records(records, batch_size=100):
    """SST レコードを Supabase にアップロード（upsert）"""
    import requests
    
    headers = {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json",
        "Prefer": "resolution=merge-duplicates"
    }
    
    uploaded = 0
    for i in range(0, len(records), batch_size):
        batch = records[i:i+batch_size]
        resp = requests.post(
            f"{SUPABASE_URL}/rest/v1/sst_daily?on_conflict=site_code,date",
            headers=headers,
            json=batch,
            timeout=60
        )
        if resp.status_code in (200, 201):
            uploaded += len(batch)
        else:
            print(f"    ⚠️ Error: {resp.status_code} {resp.text[:200]}")
    
    return uploaded


def get_temp_emoji(sst):
    """水温を絵文字で表現"""
    if sst is None:
        return "❓"
    if sst >= 29:
        return "🔥"
    elif sst >= 26:
        return "😊"
    elif sst >= 23:
        return "🌊"
    else:
        return "🥶"


def build_telegram_message(results, total_count, elapsed, errors):
    """Telegram通知メッセージを生成"""
    now_jst = datetime.now(JST)
    
    lines = [
        f"🌡️ SST日次更新 ({now_jst.strftime('%m/%d %H:%M JST')})",
        "━━━━━━━━━━━━━━━"
    ]
    
    # 各サイトの最新SST
    for site in SITES:
        latest = get_latest_sst(site["code"])
        if latest:
            sst = latest["sst"]
            emoji = get_temp_emoji(sst)
            lines.append(f"{emoji} {site['name']}: {sst:.1f}℃ ({latest['date']})")
        else:
            lines.append(f"❓ {site['name']}: データなし")
    
    lines.append("━━━━━━━━━━━━━━━")
    
    # 結果サマリ
    if errors:
        lines.append(f"⚠️ {total_count}件更新 (エラーあり)")
    elif total_count == 0:
        lines.append("✅ 更新なし（最新）")
    else:
        lines.append(f"✅ {total_count}件更新 ({elapsed:.0f}秒)")
    
    lines.append("🔥29℃↑ 😊26-28℃ 🌊23-25℃ 🥶22℃↓")
    
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description='NASA MUR SST 日次更新')
    parser.add_argument('--site', type=str, help='特定サイトのみ (sesoko/manza/ogasawara)')
    parser.add_argument('--full', action='store_true', help='全期間一括（2002〜）')
    parser.add_argument('--dry-run', action='store_true', help='確認のみ')
    parser.add_argument('--no-notify', action='store_true', help='通知なし')
    args = parser.parse_args()
    
    check_env()
    
    start_time = time.time()
    now = datetime.now(UTC)
    
    # NASAデータの遅延を考慮した終了日
    end_date = (now - timedelta(days=DATA_DELAY_DAYS)).strftime("%Y-%m-%d")
    
    print("=" * 50)
    print("NASA MUR SST 日次更新")
    print("=" * 50)
    print(f"📅 現在: {now.strftime('%Y-%m-%d %H:%M')} (UTC)")
    print(f"📅 データ終了日: {end_date} (NASA遅延 {DATA_DELAY_DAYS}日)")
    print(f"🕐 モード: {'全期間一括' if args.full else '差分更新'}")
    print()
    
    # 対象サイト
    if args.site:
        sites = [s for s in SITES if s["code"] == args.site]
        if not sites:
            print(f"❌ 不明なサイト: {args.site}")
            return
    else:
        sites = SITES
    
    print(f"📍 対象サイト: {len(sites)}箇所")
    
    # 各サイトの取得範囲を決定
    site_ranges = []
    for site in sites:
        code = site["code"]
        
        if args.full:
            start_date = FULL_START_DATE
        else:
            # 差分更新: DB最新日の翌日から
            latest = get_latest_date(code)
            if latest:
                start_date = (latest + timedelta(days=1)).strftime("%Y-%m-%d")
            else:
                # データなし → 全期間
                start_date = FULL_START_DATE
        
        # 開始日 > 終了日 なら更新不要
        if start_date > end_date:
            print(f"   - {site['name']} ({code}): 最新 ✅")
            continue
        
        site_ranges.append({
            "site": site,
            "start_date": start_date,
            "end_date": end_date
        })
        print(f"   - {site['name']} ({code}): {start_date} 〜 {end_date}")
    
    if not site_ranges:
        print("\n✅ 全サイト最新です")
        if not args.no_notify:
            msg = build_telegram_message([], 0, 0, [])
            send_telegram(msg)
        return
    
    print()
    
    if args.dry_run:
        print("🔍 dry-run: 実行しません")
        return
    
    # 実行
    results = []
    errors = []
    total = 0
    
    for sr in site_ranges:
        site = sr["site"]
        code = site["code"]
        print(f"🌡️ {site['name']} ({code})...")
        
        try:
            # NASA ERDDAPから取得
            sst_data = fetch_sst_period(
                sr["start_date"],
                sr["end_date"],
                site["lat"],
                site["lon"]
            )
            print(f"   取得: {len(sst_data)}日分")
            
            if sst_data:
                # レコード整形
                records = [
                    {
                        "site_code": code,
                        "date": d["date"],
                        "sst": d["sst"],
                        "source": "nasa_mur"
                    }
                    for d in sst_data
                ]
                
                # アップロード
                uploaded = upload_sst_records(records)
                print(f"   ✅ {uploaded}件 upsert")
                total += uploaded
                results.append({"site": code, "count": uploaded, "status": "ok"})
            else:
                print("   ⚠️ データなし")
                results.append({"site": code, "count": 0, "status": "no_data"})
                
        except Exception as e:
            print(f"   ❌ {e}")
            results.append({"site": code, "count": 0, "status": "error", "error": str(e)})
            errors.append({"site": code, "error": str(e)})
        
        print()
        time.sleep(1)  # API負荷軽減
    
    elapsed = time.time() - start_time
    
    print("=" * 50)
    print(f"✅ 完了: 合計 {total}件 ({elapsed:.1f}秒)")
    print("=" * 50)
    
    # Telegram通知
    if not args.no_notify:
        msg = build_telegram_message(results, total, elapsed, errors)
        send_telegram(msg, is_error=bool(errors))


if __name__ == "__main__":
    main()
