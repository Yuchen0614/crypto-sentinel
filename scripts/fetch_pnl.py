#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
每日績效快照：把追蹤中的大戶錢包「近 N 小時已實現盈虧」寫成小檔，供帶單頁顯示。

為什麼要這支腳本（而不是全部在瀏覽器算）：
  * 瀏覽器端的帳本存在 localStorage，清快取就沒了；這份快照是伺服器端的耐久記錄。
  * Hyperliquid 單次最多回 2000 筆成交，活躍錢包幾十分鐘就滿了；
    在伺服器端可以用「分段時間窗」把整段期間補齊，得到完整的已實現盈虧。

資料來源（公開端點、無需金鑰）：
  POST https://api.hyperliquid.xyz/info  {"type":"userFillsByTime","user":...,"startTime":...}

輸出：data/pnl-daily.json
由 GitHub Actions 每日執行（.github/workflows/refresh-pnl.yml）。
"""
import argparse
import json
import os
import sys
import time
import urllib.request
import urllib.error
from datetime import datetime, timezone

HL = "https://api.hyperliquid.xyz/info"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WHALES = os.path.join(ROOT, "data", "whales.json")
OUT = os.path.join(ROOT, "data", "pnl-daily.json")
CACHE_DIR = os.path.join(ROOT, ".cache")
PROGRESS = os.path.join(CACHE_DIR, "pnl_progress.json")

WINDOW_HOURS = 24        # 快照回看期間
CHUNK_HOURS = 2          # 每段時間窗（縮小以避開 2000 筆上限）
SLEEP = 0.8              # 每個請求間隔，避免打太快（Actions 比我們本機更容易被限流）
MAX_SLEEP = 3.0          # 遇到 429 時全域間隔自動拉長的上限
BACKOFFS = [2.0, 4.0, 8.0, 16.0]  # 遇到 429 的指數退避秒數（最多 4 次）
MAX_FAIL_RATIO = 0.20    # 失敗比例超過 20% 就中止，不覆蓋舊資料


class Throttle:
    """全域節流：每個請求間隔 ≥ SLEEP，遇到 429 時自動拉長（×1.5，上限 MAX_SLEEP）。"""

    def __init__(self):
        self.sleep = SLEEP
        self.last = 0.0
        self.count_429 = 0
        self.count_requests = 0
        self.count_retries = 0

    def wait(self):
        now = time.monotonic()
        gap = now - self.last
        if gap < self.sleep:
            time.sleep(self.sleep - gap)
        self.last = time.monotonic()
        self.count_requests += 1

    def hit_429(self):
        self.count_429 += 1
        old = self.sleep
        self.sleep = min(MAX_SLEEP, self.sleep * 1.5)
        return old, self.sleep


_throttle = Throttle()


def post(body, timeout=60):
    """POST 到 Hyperliquid，遇到 429 走指數退避，其他錯誤也重試。"""
    data = json.dumps(body).encode("utf-8")
    attempt = 0
    while attempt <= len(BACKOFFS):
        _throttle.wait()
        req = urllib.request.Request(HL, data=data, method="POST", headers={
            "Content-Type": "application/json",
            "User-Agent": "crypto-sentinel/1.0 (+https://github.com/Yuchen0614/crypto-sentinel)",
        })
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < len(BACKOFFS):
                backoff = BACKOFFS[attempt]
                old_s, new_s = _throttle.hit_429()
                print("    429 → 退避 %.1fs（第 %d 次），間隔 %.2fs → %.2fs" % (
                    backoff, attempt + 1, old_s, new_s), file=sys.stderr)
                time.sleep(backoff)
                attempt += 1
                _throttle.count_retries += 1
                continue
            if attempt == len(BACKOFFS):
                print("  請求失敗（HTTP %d）：%s" % (e.code, e), file=sys.stderr)
                return None
        except Exception as e:                                   # noqa: BLE001
            if attempt == len(BACKOFFS):
                print("  請求失敗：%s" % e, file=sys.stderr)
                return None
            time.sleep(1.5 * (attempt + 1))
            attempt += 1
            _throttle.count_retries += 1
    return None


def wallet_pnl(addr, start_ms, now_ms):
    """分段抓成交，加總平倉成交的 closedPnl（真正的已實現盈虧）。"""
    realized = 0.0
    fees = 0.0
    closes = 0
    wins = 0
    coins = {}
    capped = False
    t0 = start_ms
    while t0 < now_ms:
        t1 = min(t0 + CHUNK_HOURS * 3600_000, now_ms)
        fills = post({"type": "userFillsByTime", "user": addr, "startTime": t0, "aggregateByTime": True})
        if fills is None:
            return None
        if isinstance(fills, list):
            if len(fills) >= 2000:
                capped = True
            for f in fills:
                d = str(f.get("dir") or "")
                if not d.startswith("Close"):
                    continue
                pnl = float(f.get("closedPnl") or 0)
                realized += pnl
                fees += float(f.get("fee") or 0)
                closes += 1
                if pnl > 0:
                    wins += 1
                c = f.get("coin") or "?"
                w = coins.setdefault(c, 0.0)
                coins[c] = w + pnl
        t0 = t1
    return {
        "realized_usd": round(realized, 2),
        "fees_usd": round(fees, 2),
        "closes": closes,
        "wins": wins,
        "win_rate": round(wins / closes, 3) if closes else None,
        "capped": capped,
        "top_coins": [{"coin": k, "realized_usd": round(v, 2)}
                      for k, v in sorted(coins.items(), key=lambda kv: -abs(kv[1]))[:5]],
    }


def save_progress(done):
    os.makedirs(CACHE_DIR, exist_ok=True)
    tmp = PROGRESS + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"done": done, "ts": time.time()}, fh)
    os.replace(tmp, PROGRESS)


def load_progress():
    if not os.path.exists(PROGRESS):
        return []
    try:
        with open(PROGRESS, encoding="utf-8") as fh:
            d = json.load(fh)
        # 進度檔太舊（>6h）就視為過期，避免續跑到昨天的資料
        if time.time() - d.get("ts", 0) > 6 * 3600:
            return []
        return d.get("done", [])
    except Exception:  # noqa: BLE001
        return []


def main():
    ap = argparse.ArgumentParser(description="Hyperliquid 大戶錢包每日已實現盈虧快照")
    ap.add_argument("--hours", type=int, default=WINDOW_HOURS, help="回看小時數（預設 %d）" % WINDOW_HOURS)
    ap.add_argument("--limit", type=int, default=0, help="只處理名單前 N 個錢包（測試用，0 = 全部）")
    ap.add_argument("--out", default=OUT, help="輸出檔案路徑")
    ap.add_argument("--resume", action="store_true", help="從 .cache/pnl_progress.json 續跑")
    args = ap.parse_args()
    hours, out_path = args.hours, args.out

    if not os.path.exists(WHALES):
        print("找不到 %s，先執行 scripts/fetch_whales.py" % WHALES)
        return 1
    with open(WHALES, encoding="utf-8") as fh:
        whales = json.load(fh).get("wallets", [])
    if args.limit:
        whales = whales[:args.limit]
    print("追蹤錢包 %d 個，回看 %d 小時" % (len(whales), hours))

    now_ms = int(time.time() * 1000)
    start_ms = now_ms - hours * 3600_000

    # 上一份快照：某個錢包這次抓不到（限流／逾時）時沿用舊數字，
    # 不要讓它從記錄裡消失（否則快照會出現破洞）。標記 stale 供前端辨識。
    prev = {}
    if os.path.exists(out_path):
        try:
            with open(out_path, encoding="utf-8") as fh:
                prev = {x["addr"]: x for x in json.load(fh).get("wallets", [])}
        except Exception:                                       # noqa: BLE001
            prev = {}

    done_set = set(load_progress()) if args.resume else set()
    if done_set:
        print("續跑：已跳過 %d 個錢包（.cache/pnl_progress.json）" % len(done_set))

    out, total, total_closes, stale_n = [], 0.0, 0, 0
    failed = []
    for i, w in enumerate(whales, 1):
        addr = str(w.get("addr", "")).lower()
        if not addr:
            continue
        if addr in done_set:
            continue
        r = wallet_pnl(addr, start_ms, now_ms)
        if r is None:
            failed.append(addr)
            old = prev.get(addr)
            if not old:
                print("  [%2d/%d] %s  抓取失敗且無舊資料，略過" % (i, len(whales), addr[:10]))
                save_progress([x["addr"] for x in out])
                continue
            r = dict(old)
            r["stale"] = True
            stale_n += 1
            print("  [%2d/%d] %s  抓取失敗，沿用上一次快照（%+0.0f）" % (
                i, len(whales), addr[:10], r.get("realized_usd") or 0))
        r["addr"] = addr
        r["name"] = w.get("name") or r.get("name") or ""
        r["account_value"] = w.get("av")
        out.append(r)
        total += r["realized_usd"]
        total_closes += r["closes"]
        save_progress([x["addr"] for x in out])
        if not r.get("stale"):
            print("  [%2d/%d] %s  %s  已實現 %+12.0f  平倉 %4d 筆" % (
                i, len(whales), addr[:10], (w.get("name") or "")[:10].ljust(10), r["realized_usd"], r["closes"]))
        time.sleep(0.6)  # 每個錢包之間稍作停頓，降低被限流機率

    # 失敗比例過高：中止，不覆蓋舊資料
    total_wallets = len(whales)
    fail_ratio = len(failed) / total_wallets if total_wallets else 0
    if fail_ratio > MAX_FAIL_RATIO:
        print("\n❌ 失敗比例 %.1f%%（%d/%d）超過 %.0f%%，保留舊檔不覆蓋。" % (
            fail_ratio * 100, len(failed), total_wallets, MAX_FAIL_RATIO * 100))
        print("  失敗錢包：%s" % ", ".join(a[:10] for a in failed[:10]))
        if len(failed) > 10:
            print("  ... 共 %d 個" % len(failed))
        return 1

    # 續跑時把之前跳過的錢包合併回來
    if done_set:
        merged = {x["addr"]: x for x in out}
        for addr in done_set:
            if addr not in merged and addr in prev:
                merged[addr] = prev[addr]
        out = list(merged.values())
        total = sum(x.get("realized_usd") or 0 for x in out)
        total_closes = sum(x.get("closes") or 0 for x in out)

    doc = {
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "window_hours": hours,
        "source": "Hyperliquid userFillsByTime（平倉成交的 closedPnl 加總）",
        "note": "分段抓取避開單次 2000 筆上限；標記 capped 的錢包在該段期間成交過多，數字可能低估。",
        "total_realized": round(total, 2),
        "total_closes": total_closes,
        "stale_wallets": stale_n,
        "failed_wallets": failed,
        "wallets": sorted(out, key=lambda x: -x["realized_usd"]),
    }
    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    tmp = out_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:            # 原子寫入：先寫暫存再置換
        json.dump(doc, fh, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, out_path)
    # 成功後清掉進度檔，避免下次誤續跑
    if os.path.exists(PROGRESS):
        try:
            os.remove(PROGRESS)
        except OSError:
            pass
    print("已寫入 %s（%d 個錢包 · 合計 %+.0f · %d 筆平倉）" % (out_path, len(out), total, total_closes))
    print("節流統計：%d 次請求 · %d 次 429 · %d 次重試 · 最終間隔 %.2fs" % (
        _throttle.count_requests, _throttle.count_429, _throttle.count_retries, _throttle.sleep))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
