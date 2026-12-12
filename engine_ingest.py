import os
import sys
import json
import time
import shutil
import datetime
import zoneinfo
import argparse
import subprocess
import concurrent.futures
import pandas as pd
import yfinance as yf

HEADERS = ["timestamp", "datetime_utc", "open", "high", "low", "close", "volume"]
OWNER = "parshant231234-eng"


def sanitize_existing_csvs(root_dir):
    """Ensure all existing CSVs enforce strict int64 volume and clean timestamps."""
    for root, _, files in os.walk(root_dir):
        if ".git" in root.split(os.sep):
            continue
        for fname in files:
            if fname.endswith(".csv") and "_1m_" in fname:
                path = os.path.join(root, fname)
                try:
                    df = pd.read_csv(path)
                    if "volume" not in df.columns:
                        continue
                    needs_clean = (
                        df["volume"].dtype != "int64"
                        or df["volume"].astype(str).str.contains(r"\.[0-9]+$", regex=True).any()
                    )
                    if needs_clean:
                        df["volume"] = (
                            pd.to_numeric(df["volume"], errors="coerce").fillna(0).clip(lower=0).astype("int64")
                        )
                        df["timestamp"] = pd.to_numeric(df["timestamp"], errors="coerce").astype("int64")
                        for c in ["open", "high", "low", "close"]:
                            if c in df.columns:
                                df[c] = pd.to_numeric(df[c], errors="coerce").round(4)
                        df = df.dropna(subset=["timestamp"]).drop_duplicates(subset=["timestamp"], keep="last").sort_values("timestamp")
                        df[HEADERS].to_csv(path, index=False)
                except Exception as e:
                    print(f"[WARN] Sanitize skipped {path}: {e}")


def fetch_symbol_1m(symbol):
    """Fetch rolling 7d 1m bars from Yahoo Finance trying standard ticker variants."""
    candidates = []
    for c in [symbol, symbol.replace(".", "-"), symbol.replace("-", ".")]:
        if c not in candidates:
            candidates.append(c)

    for cand in candidates:
        for _ in range(2):
            try:
                ticker = yf.Ticker(cand)
                df = ticker.history(period="7d", interval="1m")
                if df is not None and not df.empty:
                    return df
            except Exception:
                time.sleep(0.5)
    return None


def save_company_data(vault_dir, symbol, company_name, df):
    """Partition 1m candles into <SYMBOL>/1m/<YYYY>/<MM>/<SYMBOL>_1m_<YYYY-MM-DD>.csv."""
    ny_tz = zoneinfo.ZoneInfo("America/New_York")
    rows = []
    for idx, row in df.iterrows():
        ts_utc = idx.to_pydatetime()
        if ts_utc.tzinfo is None:
            ts_utc = ts_utc.replace(tzinfo=datetime.timezone.utc)
        else:
            ts_utc = ts_utc.astimezone(datetime.timezone.utc)

        if pd.isna(row["Open"]) or pd.isna(row["High"]) or pd.isna(row["Low"]) or pd.isna(row["Close"]):
            continue

        epoch_ms = int(ts_utc.timestamp() * 1000)
        dt_utc_str = ts_utc.strftime("%Y-%m-%d %H:%M:%S")
        date_str = ts_utc.astimezone(ny_tz).strftime("%Y-%m-%d")

        raw_vol = row.get("Volume", 0)
        try:
            vol_int = max(0, int(round(float(raw_vol)))) if pd.notna(raw_vol) else 0
        except Exception:
            vol_int = 0

        rows.append({
            "timestamp": epoch_ms,
            "datetime_utc": dt_utc_str,
            "open": round(float(row["Open"]), 4),
            "high": round(float(row["High"]), 4),
            "low": round(float(row["Low"]), 4),
            "close": round(float(row["Close"]), 4),
            "volume": vol_int,
            "date_key": date_str,
        })

    if not rows:
        return 0

    full_df = pd.DataFrame(rows)
    all_dates = sorted(full_df["date_key"].unique())
    # Only overwrite existing timestamps for the 2 latest trading dates (reconciles closing auction volume
    # without causing old finalized dates to flip-flop on Yahoo Finance mirror retries).
    recent_reconcile_dates = set(all_dates[-2:]) if len(all_dates) >= 2 else set(all_dates)
    total_candles = 0

    for date_str, group in full_df.groupby("date_key"):
        year, month, _ = date_str.split("-")
        folder = os.path.join(vault_dir, symbol, "1m", year, month)
        os.makedirs(folder, exist_ok=True)
        csv_path = os.path.join(folder, f"{symbol}_1m_{date_str}.csv")

        to_write = group[HEADERS].copy()
        to_write["volume"] = pd.to_numeric(to_write["volume"], errors="coerce").fillna(0).clip(lower=0).astype("int64")
        to_write["timestamp"] = pd.to_numeric(to_write["timestamp"], errors="coerce").astype("int64")

        if os.path.exists(csv_path):
            existing = pd.read_csv(csv_path)
            is_recent = date_str in recent_reconcile_dates
            existing_ts = set(existing["timestamp"]) if "timestamp" in existing.columns else set()
            new_ts = set(to_write["timestamp"]) - existing_ts
            if not is_recent and len(new_ts) == 0:
                total_candles += len(existing)
                continue

            combined = pd.concat([existing, to_write], ignore_index=True)
            combined = combined.drop_duplicates(subset=["timestamp"], keep="last").sort_values("timestamp")
            combined["volume"] = pd.to_numeric(combined["volume"], errors="coerce").fillna(0).clip(lower=0).astype("int64")
            combined["timestamp"] = pd.to_numeric(combined["timestamp"], errors="coerce").astype("int64")
            for c in ["open", "high", "low", "close"]:
                if c in combined.columns:
                    combined[c] = pd.to_numeric(combined[c], errors="coerce").round(4)

            new_csv_str = combined[HEADERS].to_csv(index=False)
            with open(csv_path, "r") as f:
                old_csv_str = f.read()

            if new_csv_str != old_csv_str:
                with open(csv_path, "w") as f:
                    f.write(new_csv_str)
            total_candles += len(combined)
        else:
            to_write = to_write.sort_values("timestamp")
            to_write[HEADERS].to_csv(csv_path, index=False)
            total_candles += len(to_write)

    sym_dir = os.path.join(vault_dir, symbol, "1m")
    os.makedirs(sym_dir, exist_ok=True)
    readme_path = os.path.join(sym_dir, "README.md")
    if not os.path.exists(readme_path):
        with open(readme_path, "w") as f:
            f.write(f"# {symbol} - 1-Minute Historical Kline Data\n\n")
            f.write(f"- **Company Name:** {company_name}\n")
            f.write(f"- **Symbol:** `{symbol}`\n")
            f.write("- **Market:** US Equities (NYSE / NASDAQ)\n")
            f.write("- **Candle Interval:** 1-Minute (`1m`)\n")
            f.write("- **Directory Structure:** `<SYMBOL>/1m/<YYYY>/<MM>/<SYMBOL>_1m_<YYYY-MM-DD>.csv`\n")
            f.write("- **Schema:** `timestamp,datetime_utc,open,high,low,close,volume`\n")

    return total_candles


def process_batch(batch_file, pat):
    with open(batch_file) as f:
        meta = json.load(f)

    batch_id = meta["batch_id"]
    vault_repo = meta["vault_repo"]
    companies = meta["companies"]
    vault_dir = f"/tmp/vault_batch_{batch_id}"

    if os.path.exists(vault_dir):
        shutil.rmtree(vault_dir, ignore_errors=True)

    print(f"\n=== Processing Batch {batch_id} -> {vault_repo} ({len(companies)} companies) ===")
    auth_url = f"https://x-access-token:{pat}@github.com/{OWNER}/{vault_repo}.git"

    clone_res = subprocess.run(
        ["git", "clone", "--depth", "1", auth_url, vault_dir],
        capture_output=True, text=True
    )
    if clone_res.returncode != 0:
        print(f"[ERROR] Failed to clone {vault_repo}: {clone_res.stderr}")
        return False

    sanitize_existing_csvs(vault_dir)

    results = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as ex:
        futs = {ex.submit(fetch_symbol_1m, c["symbol"]): c for c in companies}
        for fut in concurrent.futures.as_completed(futs):
            c = futs[fut]
            try:
                results[c["symbol"]] = (c["name"], fut.result())
            except Exception:
                results[c["symbol"]] = (c["name"], None)

    ok_count = 0
    total_candles = 0
    for c in companies:
        sym = c["symbol"]
        cname, df = results.get(sym, (c["name"], None))
        if df is not None and not df.empty:
            candles = save_company_data(vault_dir, sym, cname, df)
            if candles > 0:
                ok_count += 1
                total_candles += candles
        else:
            print(f"[WARN] No 1m data returned for {sym}")

    print(f"Batch {batch_id}: {ok_count}/{len(companies)} stocks fetched, {total_candles} candles.")

    subprocess.run(["git", "config", "user.name", "github-actions[bot]"], cwd=vault_dir, check=True)
    subprocess.run(["git", "config", "user.email", "github-actions[bot]@users.noreply.github.com"], cwd=vault_dir, check=True)
    subprocess.run(["git", "add", "-A"], cwd=vault_dir, check=True)

    diff_res = subprocess.run(["git", "diff", "--staged", "--quiet"], cwd=vault_dir)
    if diff_res.returncode != 0:
        msg = f"Automated daily USA 1m kline capture (Batch {batch_id}: {ok_count}/{len(companies)} companies)"
        subprocess.run(["git", "commit", "-m", msg], cwd=vault_dir, check=True)
        pushed = False
        for attempt in range(3):
            push_res = subprocess.run(["git", "push", "origin", "HEAD"], cwd=vault_dir, capture_output=True, text=True)
            if push_res.returncode == 0:
                pushed = True
                print(f"[PUSHED] Updated private vault {vault_repo}")
                break
            print(f"[PUSH RETRY {attempt+1}] Re-pulling {vault_repo}: {push_res.stderr}")
            subprocess.run(["git", "pull", "--rebase", "origin", "main"], cwd=vault_dir, capture_output=True)
            time.sleep(2)
        if not pushed:
            shutil.rmtree(vault_dir, ignore_errors=True)
            return False
    else:
        print(f"[NO-DIFF] {vault_repo} is already up-to-date.")

    shutil.rmtree(vault_dir, ignore_errors=True)
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--batches", required=True, help="Comma-separated batch IDs, e.g. 1,2,3")
    args = parser.parse_args()

    pat = os.environ.get("VAULT_PAT", "").strip()
    if not pat:
        print("[FATAL] VAULT_PAT environment variable is missing!")
        sys.exit(1)

    batch_ids = [b.strip() for b in args.batches.split(",") if b.strip()]
    all_ok = True
    for bid in batch_ids:
        bfile = os.path.join("batches", f"batch_{int(bid):03d}.json")
        if not os.path.exists(bfile):
            print(f"[WARN] Batch manifest missing: {bfile}")
            continue
        ok = process_batch(bfile, pat)
        if not ok:
            all_ok = False

    if not all_ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
