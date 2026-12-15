"""
Table 2 of the paper -- supply current and energy per delivered packet.

Inputs : current_v3_summary.csv                      (this folder, written by logger_v3.py)
         ../case_study/case_study_v2_stats.csv        (written by make_fig05_case_study_v2.py;
                                                       run that script first)
Method : I_avg, dI = I_avg - I_idle and median burst current per file, averaged over CH1/6/13.
         E_TX  = V * dI    / (R * (1 - PLR))
         E_tot = V * I_avg / (R * (1 - PLR))
         V = 5.06 V (5 V input, board regulator included), R = 100 packets/s,
         PLR = mean case-study loss at 1 m for the same request and channel;
         the rejected requests (0, -20 dBm) take the loss of +2 dBm.
         Percentages are relative to +20 dBm (ratio of the channel means).
Output : energy_table.csv
"""
import csv
from pathlib import Path

HERE = Path(__file__).resolve().parent
V, R = 5.06, 100.0
REQS = [20, 16, 12, 8, 4, 2, 0, -20]
CHS = [1, 6, 13]

cur = {}
for r in csv.DictReader(open(HERE / "current_v3_summary.csv")):
    if r["tx_found"] != "True":
        continue                       # setup/test rows without a TX burst
    _, ch, tag = r["file"].replace(".csv", "").split("_")   # current_ch06_p20dBm
    q = int(tag[1:3]) * (1 if tag[0] == "p" else -1)
    cur[(int(ch[2:]), q)] = (float(r["I_tx_mean_mA"]), float(r["dI_mA"]),
                              float(r["burst_median_mA"]))

loss = {}
for r in csv.DictReader(open(HERE.parent / "case_study" / "case_study_v2_stats.csv")):
    if float(r["distance_m"]) == 1.0:
        loss[(int(r["channel"]), int(r["req_dBm"]))] = float(r["loss_mean"]) / 100


def mean(x):
    return sum(x) / len(x)


rows, ref = [], None
for q in REQS:
    I = [cur[(c, q)][0] for c in CHS]
    dI = [cur[(c, q)][1] for c in CHS]
    B = [cur[(c, q)][2] for c in CHS]
    plr = [loss[(c, max(q, 2))] for c in CHS]
    etx = [V * d / (R * (1 - p)) for d, p in zip(dI, plr)]
    etot = [V * i / (R * (1 - p)) for i, p in zip(I, plr)]
    if ref is None:
        ref = (mean(etx), mean(etot))
    rows.append([q, mean(I), mean(dI), mean(B), mean(etx),
                 100 * mean(etx) / ref[0], 100 * mean(etot) / ref[1]])

with open(HERE / "energy_table.csv", "w", newline="") as fh:
    w = csv.writer(fh)
    w.writerow(["request_dBm", "I_avg_mA", "dI_mA", "I_burst_median_mA",
                "E_TX_mJ", "E_TX_pct", "E_tot_pct"])
    for r in rows:
        w.writerow([r[0]] + [f"{x:.2f}" for x in r[1:]])
        print(f"{r[0]:+4d}  I_avg {r[1]:6.1f}  dI {r[2]:5.1f}  burst {r[3]:4.0f}  "
              f"E_TX {r[4]:.2f} mJ  {r[5]:4.0f} %  E_tot {r[6]:5.1f} %")
