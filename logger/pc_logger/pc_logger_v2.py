"""
pc_logger_v2.py — case-study logger (review revision, 2026-12-03)

Reads the cs_rx_v2 board over USB serial, starts each run, saves one CSV per run
and prints a per-level summary (received packets, loss with 95 % Wilson interval,
RSSI mean/std, duplicates, out-of-order).

    pip install pyserial
    python pc_logger_v2.py --port COM16            (RX board)
    python pc_logger_v2.py --port COM16 --runs 3 --out ..\\..\\review_tests\\case_study_v2

Run order: odd runs high->low (+20 ... +2 dBm), even runs low->high.
Before each run check that the TX LED shows the same channel colour as the RX
(red = CH1, green = CH6, blue = CH13).
"""
import argparse
import csv
import math
import os
import statistics as st
import sys
import time
from datetime import datetime

try:
    import serial
except ImportError:
    sys.exit("pyserial is missing:  pip install pyserial")

PKT_FIELDS = ["run", "order", "level", "req_dBm", "raw_applied", "seq", "tx_ts_us",
              "rx_ts_us", "inter_us", "rssi", "noise", "rate", "sig_len", "ch",
              "bb_format", "rx_state"]
N_LEVELS = 6
PKTS_PER_LEVEL = 1000
RUN_TIMEOUT_S = 150        # whole sweep is about 66 s plus a 3 s countdown
QUIET_END_S = 8            # no packet for this long after the last level -> run finished


def wilson(k, n, z=1.96):
    """95 % Wilson interval (percent) for k losses out of n."""
    if n == 0:
        return float("nan"), float("nan")
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return 100 * max(0.0, c - h), 100 * min(1.0, c + h)


def ask(prompt, default=None):
    s = input(f"{prompt}" + (f" [{default}]" if default is not None else "") + ": ").strip()
    return s if s else (str(default) if default is not None else "")


def query_channel(ser):
    ser.reset_input_buffer()
    ser.write(b"CMD:CH\n")
    t0 = time.time()
    while time.time() - t0 < 2:
        line = ser.readline().decode(errors="ignore").strip()
        if line.startswith("RX:CH="):
            return int(line.split("=")[1])
    return None


def run_once(ser, run, order, meta, out_dir):
    order_txt = "asc" if order else "desc"
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    fname = f"CS_CH{meta['channel']}_{meta['distance_m']}m_run{run}_{order_txt}_{stamp}.csv"
    path = os.path.join(out_dir, fname)

    ser.reset_input_buffer()
    ser.write(f"CMD:START,{run},{order}\n".encode())
    print(f"  -> start sent (run {run}, {order_txt}); waiting for packets ...")

    rows, t_start, t_last = [], time.time(), None
    levels_seen = set()
    while True:
        line = ser.readline().decode(errors="ignore").strip()
        now = time.time()
        if line.startswith("PKT:"):
            parts = line[4:].split(",")
            if len(parts) != len(PKT_FIELDS):
                continue
            rec = dict(zip(PKT_FIELDS, parts))
            if int(rec["run"]) != run:          # stale packet from a previous run
                continue
            rows.append(rec)
            levels_seen.add(rec["level"])
            t_last = now
            if len(rows) % 1000 == 0:
                print(f"     {len(rows)} packets, levels seen {len(levels_seen)}/{N_LEVELS}")
        elif line.startswith(("MARKER:", "CMD:", "TIMEOUT", "RX:")):
            print("     " + line)
        if t_last and len(levels_seen) >= N_LEVELS and now - t_last > QUIET_END_S:
            break
        if t_last and now - t_last > 30:
            print("  !! no packet for 30 s — stopping this run")
            break
        if now - t_start > RUN_TIMEOUT_S:
            print("  !! run timeout")
            break

    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["distance_m", "channel", "env", "note", "date_time"] + PKT_FIELDS)
        for r in rows:
            w.writerow([meta["distance_m"], meta["channel"], meta["env"], meta["note"], stamp]
                       + [r[k] for k in PKT_FIELDS])
    print(f"  saved {len(rows)} packets -> {path}")
    return rows, stamp


def summarise(rows, run, order, meta, stamp, summary_path):
    by = {}
    for r in rows:
        by.setdefault(int(r["level"]), []).append(r)
    out = []
    print(f"\n  level  req  raw   N    dup  ooo   loss%   95% CI        RSSI mean  std")
    for lvl in sorted(by):
        rs = by[lvl]
        seqs = [int(r["seq"]) for r in rs]
        uniq = set(s for s in seqs if 0 <= s < PKTS_PER_LEVEL)
        dup = len(seqs) - len(set(seqs))
        ooo = sum(1 for a, b in zip(seqs, seqs[1:]) if b < a)
        lost = PKTS_PER_LEVEL - len(uniq)
        lo, hi = wilson(lost, PKTS_PER_LEVEL)
        rssi = [int(r["rssi"]) for r in rs]
        raws = sorted(set(int(r["raw_applied"]) for r in rs))
        req = rs[0]["req_dBm"]
        m, sd = st.mean(rssi), (st.stdev(rssi) if len(rssi) > 1 else 0.0)
        print(f"  {lvl:5d} {req:>4} {','.join(map(str, raws)):>4} {len(uniq):5d} {dup:4d} {ooo:4d} "
              f"{100 * lost / PKTS_PER_LEVEL:6.2f}  [{lo:4.2f}, {hi:4.2f}]  {m:8.2f} {sd:5.2f}")
        out.append(dict(date_time=stamp, distance_m=meta["distance_m"], channel=meta["channel"],
                        env=meta["env"], run=run, order="asc" if order else "desc", level=lvl,
                        req_dBm=req, raw_applied=";".join(map(str, raws)), n_received=len(uniq),
                        duplicates=dup, out_of_order=ooo,
                        loss_pct=round(100 * lost / PKTS_PER_LEVEL, 3),
                        loss_ci_low=round(lo, 3), loss_ci_high=round(hi, 3),
                        rssi_mean=round(m, 3), rssi_std=round(sd, 3)))
    if len(by) < N_LEVELS:
        print(f"  !! only {len(by)} of {N_LEVELS} levels received — check channel / TX, repeat this run")
    new = not os.path.exists(summary_path)
    with open(summary_path, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(out[0].keys()) if out else ["date_time"])
        if new:
            w.writeheader()
        w.writerows(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", required=True, help="RX board COM port, e.g. COM16")
    ap.add_argument("--baud", type=int, default=921600)
    ap.add_argument("--runs", type=int, default=3)
    ap.add_argument("--out", default=os.path.join("..", "..", "review_tests", "case_study_v2"))
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    summary_path = os.path.join(a.out, "case_study_v2_summary.csv")

    ser = serial.Serial(a.port, a.baud, timeout=0.5)
    time.sleep(0.5)
    print(f"Connected to {a.port} @ {a.baud}. Output folder: {os.path.abspath(a.out)}")

    while True:
        ch = query_channel(ser)
        print(f"\nRX channel reported: {ch if ch else 'unknown (check RX LED)'}")
        meta = {
            "channel": ask("Channel (1/6/13)", ch if ch else 6),
            "distance_m": ask("Distance (m)", "1.0"),
            "env": ask("Environment code", "LOS"),
            "note": ask("Note", ""),
        }
        for run in range(1, a.runs + 1):
            order = 0 if run % 2 == 1 else 1
            k = ask(f"\nRun {run}/{a.runs} ({'low->high' if order else 'high->low'}): "
                    f"Enter = start, s = skip, q = quit", "")
            if k.lower() == "q":
                ser.close()
                return
            if k.lower() == "s":
                continue
            rows, stamp = run_once(ser, run, order, meta, a.out)
            if rows:
                summarise(rows, run, order, meta, stamp, summary_path)
        if ask("\nNext position/channel? (y/n)", "y").lower() != "y":
            break
    ser.close()
    print(f"Done. Summary: {summary_path}")


if __name__ == "__main__":
    main()
