"""
pc_logger_v2_gui.py — case-study logger with a window (review revision, 2026-12-03)

    pip install pyserial
    python pc_logger_v2_gui.py

1. Connect (default COM15, 921600 baud = RX board running cs_rx_v2)
2. Set channel / distance / note  (Read CH asks the RX which channel it is on)
3. Start run  -> run 1 high->low, run 2 low->high, run 3 high->low ...
4. After each run the table shows N, loss % with 95 % CI and RSSI per level
5. "Next position" resets the run counter for a new channel / distance

Files (one per run + summary) are written to  Ai_iot_esp32/review_tests/case_study_v2/
"""
import csv
import math
import os
import queue
import statistics as st
import threading
import time
import tkinter as tk
from datetime import datetime
from tkinter import messagebox, ttk

try:
    import serial
except ImportError:                                   # pragma: no cover
    serial = None

DEFAULT_PORT = "COM15"
BAUD = 921600
PKT_FIELDS = ["run", "order", "level", "req_dBm", "raw_applied", "seq", "tx_ts_us",
              "rx_ts_us", "inter_us", "rssi", "noise", "rate", "sig_len", "ch",
              "bb_format", "rx_state"]
N_LEVELS = 6
PKTS_PER_LEVEL = 1000
RUN_TIMEOUT_S = 150
QUIET_END_S = 8
NO_PKT_ABORT_S = 30
HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.normpath(os.path.join(HERE, "..", "..", "review_tests", "case_study_v2"))


def wilson(k, n, z=1.96):
    if n == 0:
        return float("nan"), float("nan")
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return 100 * max(0.0, c - h), 100 * min(1.0, c + h)


def summarise(rows):
    """Per-level summary list of dicts."""
    by = {}
    for r in rows:
        by.setdefault(int(r["level"]), []).append(r)
    out = []
    for lvl in sorted(by):
        rs = by[lvl]
        seqs = [int(r["seq"]) for r in rs]
        uniq = set(s for s in seqs if 0 <= s < PKTS_PER_LEVEL)
        lost = PKTS_PER_LEVEL - len(uniq)
        lo, hi = wilson(lost, PKTS_PER_LEVEL)
        rssi = [int(r["rssi"]) for r in rs]
        out.append(dict(
            level=lvl, req_dBm=rs[0]["req_dBm"],
            raw_applied=";".join(map(str, sorted(set(int(r["raw_applied"]) for r in rs)))),
            n_received=len(uniq), duplicates=len(seqs) - len(set(seqs)),
            out_of_order=sum(1 for a, b in zip(seqs, seqs[1:]) if b < a),
            loss_pct=round(100 * lost / PKTS_PER_LEVEL, 3),
            loss_ci_low=round(lo, 3), loss_ci_high=round(hi, 3),
            rssi_mean=round(st.mean(rssi), 3),
            rssi_std=round(st.stdev(rssi), 3) if len(rssi) > 1 else 0.0))
    return out


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Case-study logger v2  (ESP32-C5, ESP-NOW)")
        self.geometry("980x720")
        self.ser = None
        self.rxq = queue.Queue()
        self.reader = None
        self.stop_reader = threading.Event()
        self.run_no = 1
        self.collecting = False
        self.rows, self.levels_seen = [], set()
        self.t_start = self.t_last = None
        self.cur_run = self.cur_order = None
        os.makedirs(OUT_DIR, exist_ok=True)
        self.summary_path = os.path.join(OUT_DIR, "case_study_v2_summary.csv")
        self._build()
        self.after(50, self._poll)

    # ---------------------------------------------------------------- UI
    def _build(self):
        pad = dict(padx=6, pady=4)
        f1 = ttk.LabelFrame(self, text="1. Connection (RX board)")
        f1.pack(fill="x", **pad)
        ttk.Label(f1, text="Port").pack(side="left", padx=4)
        self.port = tk.StringVar(value=DEFAULT_PORT)
        ttk.Entry(f1, textvariable=self.port, width=10).pack(side="left")
        self.btn_conn = ttk.Button(f1, text="Connect", command=self.toggle_conn)
        self.btn_conn.pack(side="left", padx=6)
        self.lbl_conn = ttk.Label(f1, text="not connected", foreground="red")
        self.lbl_conn.pack(side="left", padx=6)

        f2 = ttk.LabelFrame(self, text="2. Position")
        f2.pack(fill="x", **pad)
        self.ch = tk.StringVar(value="6")
        self.dist = tk.StringVar(value="1.0")
        self.env = tk.StringVar(value="LOS")
        self.note = tk.StringVar(value="")
        self.nruns = tk.IntVar(value=3)
        for lab, w in [("Channel", ttk.Combobox(f2, textvariable=self.ch, values=["1", "6", "13"], width=5)),
                       ("Distance (m)", ttk.Combobox(f2, textvariable=self.dist, values=["0.5", "1.0", "2.0"], width=6)),
                       ("Env", ttk.Entry(f2, textvariable=self.env, width=8)),
                       ("Note", ttk.Entry(f2, textvariable=self.note, width=22)),
                       ("Runs", ttk.Spinbox(f2, from_=1, to=10, textvariable=self.nruns, width=4))]:
            ttk.Label(f2, text=lab).pack(side="left", padx=(8, 2))
            w.pack(side="left")
        ttk.Button(f2, text="Read CH from RX", command=self.read_ch).pack(side="left", padx=8)

        f3 = ttk.LabelFrame(self, text="3. Run")
        f3.pack(fill="x", **pad)
        self.btn_start = ttk.Button(f3, text="", command=self.start_run)
        self.btn_start.pack(side="left", padx=6, ipady=6)
        ttk.Button(f3, text="Cancel run", command=self.cancel_run).pack(side="left", padx=6)
        ttk.Button(f3, text="Next position (reset runs)", command=self.next_position).pack(side="left", padx=6)
        self.prog = ttk.Progressbar(f3, length=260, maximum=N_LEVELS * PKTS_PER_LEVEL)
        self.prog.pack(side="left", padx=10)
        self.lbl_prog = ttk.Label(f3, text="idle")
        self.lbl_prog.pack(side="left")
        self._update_start_label()

        f4 = ttk.LabelFrame(self, text="4. Result of the last run")
        f4.pack(fill="both", expand=True, **pad)
        cols = ("level", "req", "raw", "N", "dup", "ooo", "loss %", "95% CI", "RSSI mean", "RSSI std")
        self.tree = ttk.Treeview(f4, columns=cols, show="headings", height=7)
        for c in cols:
            self.tree.heading(c, text=c)
            self.tree.column(c, width=85, anchor="center")
        self.tree.pack(fill="x")
        self.tree.tag_configure("warn", background="#ffd6d6")
        self.lbl_res = ttk.Label(f4, text="")
        self.lbl_res.pack(anchor="w")

        f5 = ttk.LabelFrame(self, text="Runs done")
        f5.pack(fill="both", expand=True, **pad)
        cols2 = ("time", "CH", "dist", "run", "order", "levels", "packets", "max loss %", "status", "file")
        self.tree2 = ttk.Treeview(f5, columns=cols2, show="headings", height=6)
        for c, w in zip(cols2, (70, 40, 50, 40, 60, 55, 70, 80, 70, 360)):
            self.tree2.heading(c, text=c)
            self.tree2.column(c, width=w, anchor="center")
        self.tree2.pack(fill="both", expand=True)

        self.log = tk.Text(self, height=7, font=("Consolas", 9))
        self.log.pack(fill="both", padx=6, pady=(0, 6))
        self._log(f"Output folder: {OUT_DIR}")

    def _log(self, s):
        self.log.insert("end", time.strftime("%H:%M:%S ") + s + "\n")
        self.log.see("end")

    def _update_start_label(self):
        order = 0 if self.run_no % 2 == 1 else 1
        txt = "high→low" if order == 0 else "low→high"
        self.btn_start.config(text=f"START  run {self.run_no}/{self.nruns.get()}  ({txt})")

    # ------------------------------------------------------------ serial
    def toggle_conn(self):
        if self.ser:
            self.stop_reader.set()
            try:
                self.ser.close()
            except Exception:
                pass
            self.ser = None
            self.btn_conn.config(text="Connect")
            self.lbl_conn.config(text="not connected", foreground="red")
            return
        if serial is None:
            messagebox.showerror("pyserial", "pip install pyserial")
            return
        try:
            self.ser = serial.Serial(self.port.get().strip(), BAUD, timeout=0.2)
        except Exception as e:
            messagebox.showerror("Serial", f"Cannot open {self.port.get()}:\n{e}\n\n"
                                 "Close idf.py monitor or other programs using the port.")
            return
        self.stop_reader.clear()
        self.reader = threading.Thread(target=self._reader, daemon=True)
        self.reader.start()
        self.btn_conn.config(text="Disconnect")
        self.lbl_conn.config(text=f"connected {self.port.get()} @ {BAUD}", foreground="green")
        self._log(f"Connected to {self.port.get()}")
        self.after(500, self.read_ch)

    def _reader(self):
        while not self.stop_reader.is_set():
            try:
                line = self.ser.readline().decode(errors="ignore").strip()
            except Exception:
                break
            if line:
                self.rxq.put((time.time(), line))

    def _send(self, s):
        if not self.ser:
            messagebox.showwarning("Not connected", "Connect to the RX port first.")
            return False
        self.ser.write((s + "\n").encode())
        return True

    def read_ch(self):
        self._send("CMD:CH")

    # --------------------------------------------------------------- run
    def start_run(self):
        if self.collecting:
            return
        if self.run_no > self.nruns.get():
            if not messagebox.askyesno("Runs done", "All runs done for this position.\nRun one more?"):
                return
        order = 0 if self.run_no % 2 == 1 else 1
        if not self._send(f"CMD:START,{self.run_no},{order}"):
            return
        self.cur_run, self.cur_order = self.run_no, order
        self.rows, self.levels_seen = [], set()
        self.t_start, self.t_last = time.time(), None
        self.collecting = True
        self.prog["value"] = 0
        self.tree.delete(*self.tree.get_children())
        self.lbl_res.config(text="")
        self.lbl_prog.config(text="waiting for TX (3 s countdown) ...")
        self._log(f"START run {self.cur_run} ({'low->high' if order else 'high->low'}) "
                  f"CH{self.ch.get()} {self.dist.get()} m")

    def cancel_run(self):
        if self.collecting:
            self.collecting = False
            self.lbl_prog.config(text="cancelled (not saved)")
            self._log("run cancelled — not saved (press BTN1+BTN2 on TX if it is still sending)")

    def next_position(self):
        if self.collecting:
            return
        self.run_no = 1
        self._update_start_label()
        self._log("next position — run counter reset; set the channel on BOTH boards")

    def _finish(self, reason):
        self.collecting = False
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        order_txt = "asc" if self.cur_order else "desc"
        fname = f"CS_CH{self.ch.get()}_{self.dist.get()}m_run{self.cur_run}_{order_txt}_{stamp}.csv"
        path = os.path.join(OUT_DIR, fname)
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["distance_m", "channel", "env", "note", "date_time"] + PKT_FIELDS)
            for r in self.rows:
                w.writerow([self.dist.get(), self.ch.get(), self.env.get(), self.note.get(), stamp]
                           + [r[k] for k in PKT_FIELDS])
        summ = summarise(self.rows)
        warn_levels = len(summ) < N_LEVELS
        for s in summ:
            bad = s["raw_applied"] not in ("80", "64", "48", "32", "16", "8")
            self.tree.insert("", "end", values=(
                s["level"], s["req_dBm"], s["raw_applied"], s["n_received"], s["duplicates"],
                s["out_of_order"], f"{s['loss_pct']:.2f}",
                f"{s['loss_ci_low']:.2f}–{s['loss_ci_high']:.2f}",
                f"{s['rssi_mean']:.2f}", f"{s['rssi_std']:.2f}"),
                tags=("warn",) if bad or s["loss_pct"] > 5 else ())
        if summ:
            new = not os.path.exists(self.summary_path)
            with open(self.summary_path, "a", newline="", encoding="utf-8") as f:
                meta = dict(date_time=stamp, distance_m=self.dist.get(), channel=self.ch.get(),
                            env=self.env.get(), run=self.cur_run, order=order_txt)
                w = csv.DictWriter(f, fieldnames=list(meta) + list(summ[0]))
                if new:
                    w.writeheader()
                for s in summ:
                    w.writerow({**meta, **s})
        status = "REPEAT" if warn_levels or not self.rows else "OK"
        maxloss = max((s["loss_pct"] for s in summ), default=float("nan"))
        self.tree2.insert("", 0, values=(
            stamp[-6:], self.ch.get(), self.dist.get(), self.cur_run, order_txt,
            f"{len(summ)}/{N_LEVELS}", len(self.rows), f"{maxloss:.2f}", status, fname))
        msg = f"run {self.cur_run}: {len(self.rows)} packets, {len(summ)}/{N_LEVELS} levels — {reason}"
        self.lbl_res.config(text=msg + ("   !! repeat this run" if status == "REPEAT" else ""),
                            foreground="red" if status == "REPEAT" else "green")
        self.lbl_prog.config(text=f"done ({status})")
        self._log(msg + f" -> {fname}")
        if status == "OK":
            self.run_no += 1
            self._update_start_label()
            if self.run_no > self.nruns.get():
                self._log("all runs for this position done — press 'Next position'")

    def _poll(self):
        try:
            while True:
                t, line = self.rxq.get_nowait()
                if line.startswith("PKT:"):
                    if not self.collecting:
                        continue
                    parts = line[4:].split(",")
                    if len(parts) != len(PKT_FIELDS):
                        continue
                    rec = dict(zip(PKT_FIELDS, parts))
                    if int(rec["run"]) != self.cur_run:
                        continue
                    self.rows.append(rec)
                    self.levels_seen.add(rec["level"])
                    self.t_last = t
                elif line.startswith("RX:CH="):
                    ch = line.split("=")[1]
                    self.ch.set(ch)
                    self._log(f"RX channel = CH{ch}  (TX LED must show the same colour)")
                elif line.startswith(("CMD:", "MARKER:", "TIMEOUT", "RX:")):
                    self._log(line)
        except queue.Empty:
            pass
        if self.collecting:
            now = time.time()
            self.prog["value"] = min(len(self.rows), N_LEVELS * PKTS_PER_LEVEL)
            self.lbl_prog.config(text=f"{len(self.rows)} packets, levels {len(self.levels_seen)}/{N_LEVELS}")
            if self.t_last and len(self.levels_seen) >= N_LEVELS and now - self.t_last > QUIET_END_S:
                self._finish("complete")
            elif self.t_last and now - self.t_last > NO_PKT_ABORT_S:
                self._finish("no packet for 30 s")
            elif not self.t_last and now - self.t_start > 20:
                self.collecting = False
                self.lbl_prog.config(text="no packets — check channel on both boards / TX power")
                self._log("no packets within 20 s — run not saved")
            elif now - self.t_start > RUN_TIMEOUT_S:
                self._finish("timeout")
        self.after(50, self._poll)


if __name__ == "__main__":
    App().mainloop()
