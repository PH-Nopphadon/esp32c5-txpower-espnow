
"""
INA219 Current Logger v3  (for ina219_reader_v3, 921600 baud, review revision 2026-12-04)

Every 0.54 ms sample is saved, so one file gives the average current and the TX bursts.

Usage:
    python logger_v3.py --port COM7
    python logger_v3.py --port COM7 --name +20ch6       (file name decided up front)

Procedure per setting:
    start logger -> wait ~5 s idle -> press BTN1 on the TX (60 s send)
    -> wait ~5 s idle after the white blinks -> Ctrl+C
On Ctrl+C the reader measures the supply voltage again, the file is saved and a
summary is printed and appended to current_v3_summary.csv.
"""
import argparse
import csv
import os
import statistics as st
import sys
import time
from datetime import datetime

try:
    import serial
    import serial.tools.list_ports
except ImportError:
    sys.exit("pyserial is missing:  pip install pyserial")

BAUD = 921600
LSB_MA = 0.1                 # raw shunt LSB 10 uV / 0.1 ohm
HERE = os.path.dirname(os.path.abspath(__file__))
SUMMARY = os.path.join(HERE, "current_v3_summary.csv")


def pick_port(forced):
    if forced:
        return forced
    ports = serial.tools.list_ports.comports()
    for i, p in enumerate(ports):
        print(f"  [{i}] {p.device}  {p.description}")
    return ports[int(input("port number: "))].device


def analyse(t_us, ma):
    """Split idle / TX by the burst spikes and summarise."""
    t = [x / 1e6 for x in t_us]
    n = len(ma)
    dt = [b - a for a, b in zip(t_us, t_us[1:])]
    med_dt = st.median(dt) if dt else 0
    gaps = [(t_us[i] / 1e6, d / 1e3) for i, d in enumerate(dt) if d > 4 * med_dt]
    first = [v for v, tt in zip(ma, t) if tt < 3.0] or ma[:1000]
    base = st.median(first)
    spike = base + 60.0
    sp = [tt for v, tt in zip(ma, t) if v > spike]
    res = dict(samples=n, duration_s=round(t[-1] - t[0], 2) if n else 0,
               median_dt_us=round(med_dt, 1), gaps=len(gaps),
               base_mA=round(base, 2))
    if len(sp) < 20:
        res.update(tx_found=False)
        return res, gaps
    ts, te = sp[0], sp[-1]
    tx = [v for v, tt in zip(ma, t) if ts <= tt <= te]
    idle = [v for v, tt in zip(ma, t) if tt < ts - 1.0 or tt > te + 1.0]
    bursts = sorted(v for v in tx if v > spike)
    res.update(tx_found=True, tx_start_s=round(ts, 2), tx_end_s=round(te, 2),
               tx_duration_s=round(te - ts, 2),
               I_tx_mean_mA=round(st.mean(tx), 3),
               I_tx_sem_mA=round(st.stdev(tx) / len(tx) ** 0.5, 3),
               I_idle_mean_mA=round(st.mean(idle), 3) if idle else None,
               dI_mA=round(st.mean(tx) - st.mean(idle), 3) if idle else None,
               burst_samples=len(bursts),
               burst_median_mA=round(st.median(bursts), 1),
               burst_p95_mA=round(bursts[int(0.95 * (len(bursts) - 1))], 1))
    return res, gaps


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port")
    ap.add_argument("--name", help="file name without .csv, e.g. +20ch6")
    a = ap.parse_args()
    port = pick_port(a.port)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    tmp_path = os.path.join(HERE, f"current_v3_{stamp}.csv")
    ser = serial.Serial(port, BAUD, timeout=0.2)
    ser.reset_input_buffer()
    print(f"[INFO] {port} @ {BAUD}  ->  {tmp_path}")
    print("[INFO] Ctrl+C to stop\n")

    bus = []
    t_us, ma = [], []
    f = open(tmp_path, "w", newline="", encoding="utf-8", buffering=1 << 20)
    w = csv.writer(f)
    w.writerow(["t_us", "raw", "current_mA"])
    last_show = time.time()
    win = []
    buf = b""
    try:
        while True:
            chunk = ser.read(ser.in_waiting or 1)
            if not chunk:
                continue
            buf += chunk
            *lines, buf = buf.split(b"\n")
            for raw in lines:
                line = raw.decode(errors="ignore").strip()
                if line.startswith("S,"):
                    p = line.split(",")
                    if len(p) != 3:
                        continue
                    try:
                        tu, r = int(p[1]), int(p[2])
                    except ValueError:
                        continue
                    c = r * LSB_MA
                    w.writerow([tu, r, f"{c:.1f}"])
                    t_us.append(tu)
                    ma.append(c)
                    win.append(c)
                elif line.startswith("BUS,"):
                    bus.append(float(line.split(",")[1]))
                    print(f"[BUS ] supply {bus[-1]:.0f} mV")
                elif line.startswith(("READY", "INFO", "ERROR")):
                    print(f"[DEV ] {line}")
            if time.time() - last_show >= 1.0 and win:
                print(f"  {len(win):5d} samples/s   mean {st.mean(win):7.2f} mA   peak {max(win):7.1f} mA")
                win, last_show = [], time.time()
    except KeyboardInterrupt:
        pass

    # final supply voltage
    ser.write(b"B")
    t_end = time.time() + 2.5
    while time.time() < t_end:
        line = ser.readline().decode(errors="ignore").strip()
        if line.startswith("BUS,"):
            bus.append(float(line.split(",")[1]))
            print(f"[BUS ] supply {bus[-1]:.0f} mV (end)")
            break
    ser.close()
    f.close()

    name = a.name or input("\nfile name (e.g. +20ch6, Enter = keep): ").strip()
    path = tmp_path
    if name:
        if not name.lower().endswith(".csv"):
            name += ".csv"
        new = os.path.join(HERE, name)
        if os.path.exists(new) and input(f"{name} exists, overwrite? (y/n): ").lower() != "y":
            new = tmp_path
        if new != tmp_path:
            os.replace(tmp_path, new)
            path = new
    print(f"[SAVED] {len(ma)} samples -> {path}")

    if not ma:
        return
    if st.median(ma) < -5.0:                   # VIN+ / VIN- swapped -> flip the sign
        print("  !! current is negative: VIN+ and VIN- are swapped. Sign flipped for the summary;"
              " the CSV keeps the raw values. Swap the wires before the next file.")
        ma = [-x for x in ma]
    res, gaps = analyse(t_us, ma)
    res = dict(file=os.path.basename(path), date_time=stamp,
               bus_start_mV=bus[0] if bus else None,
               bus_end_mV=bus[-1] if len(bus) > 1 else None, **res)
    print("\n── summary ──")
    for k, v in res.items():
        print(f"  {k:16s} {v}")
    if gaps:
        print(f"  !! {len(gaps)} gaps in the data (first at {gaps[0][0]:.2f} s, {gaps[0][1]:.1f} ms)"
              " — includes the 1 s bus measurement at the end")
    if not res.get("tx_found"):
        print("  !! no TX bursts found — was BTN1 pressed / is the board powered through the INA219?")
    new = not os.path.exists(SUMMARY)
    keys = ["file", "date_time", "bus_start_mV", "bus_end_mV", "samples", "duration_s",
            "median_dt_us", "gaps", "base_mA", "tx_found", "tx_start_s", "tx_end_s",
            "tx_duration_s", "I_tx_mean_mA", "I_tx_sem_mA", "I_idle_mean_mA", "dI_mA",
            "burst_samples", "burst_median_mA", "burst_p95_mA"]
    with open(SUMMARY, "a", newline="", encoding="utf-8") as sf:
        sw = csv.DictWriter(sf, fieldnames=keys, extrasaction="ignore")
        if new:
            sw.writeheader()
        sw.writerow(res)
    print(f"[SUMMARY] appended -> {SUMMARY}")


if __name__ == "__main__":
    main()
