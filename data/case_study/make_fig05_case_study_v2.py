"""
Fig. 5 (v2, review revision 2026-12-06) -- case study: RSSI and packet loss vs TX request
  Columns : CH1 | CH6 | CH13
  Top row : RSSI (mean of the 3 run means; error bar = min-max of the run means)
  Bottom  : packet loss (mean of 3 runs; error bar = min-max of the runs), symlog axis
  Lines   : distance 0.5, 1, 1.5, 2, 2.5, 3 m
Input  : cs_ch<cc>_d<d>m_run<r>_<order>.csv in this folder
         (6 requests +20..+2 dBm, 1000 packets each; loss = 1 - distinct seq / 1000)
         The incomplete CH6 3 m repeat is kept in excluded_incomplete_repeat/ and not read.
Output : fig05_case_study_v2.jpg (122 mm wide, 400 dpi), case_study_v2_stats.csv
Usage  : python make_fig05_case_study_v2.py
"""
from pathlib import Path
import collections
import csv

import matplotlib.pyplot as plt
import numpy as np

# ============================== SETTINGS ==============================
HERE = Path(__file__).resolve().parent
DATA = HERE
EXCLUDE = ["135247", "135415"]
OUT_FILE = HERE / "fig05_case_study_v2.jpg"
STATS_OUT = HERE / "case_study_v2_stats.csv"

FIG_WIDTH_MM = 122
FIG_HEIGHT_MM = 78
DPI = 400
HEIGHT_RATIO = (2.0, 1.2)
FONT_FAMILY = ["Times New Roman", "Times", "Liberation Serif", "DejaVu Serif"]
FONT_SIZE = 8
TICK_SIZE = 6.5
LEGEND_SIZE = 6.5

CHANNELS = [1, 6, 13]
DISTANCES = [0.5, 1.0, 1.5, 2.0, 2.5, 3.0]
REQUESTS = [2, 4, 8, 12, 16, 20]
RSSI_RANGE = (-80, -40)
LOSS_TICKS = [0, 1, 2, 5, 10, 20, 40]
LOSS_RANGE = (0, 45)
DIST_COLORS = ["#08306b", "#2171b5", "#4eb3d3", "#41ab5d", "#fd8d3c", "#d7301f"]
DIST_MARKERS = ["o", "s", "^", "D", "v", "P"]
LINE_WIDTH = 0.8
MARKER_SIZE = 2.6
CAPSIZE = 1.2
# =====================================================================


def load():
    """-> dict[(ch, d, req)] = list of (run, loss_pct, rssi_mean, rssi_std, noise_mean)"""
    out = collections.defaultdict(list)
    for fn in sorted(DATA.glob("cs_*.csv")):
        if any(x in fn.name for x in EXCLUDE):
            continue
        by = collections.defaultdict(list)
        with fn.open() as fh:
            rows = list(csv.DictReader(fh))
        for r in rows:
            by[int(r["req_dBm"])].append(r)
        ch, d, run = int(rows[0]["channel"]), float(rows[0]["distance_m"]), int(rows[0]["run"])
        for q, rs in by.items():
            n = len({int(r["seq"]) for r in rs})
            rssi = np.array([int(r["rssi"]) for r in rs])
            noise = np.array([int(r["noise"]) for r in rs])
            out[(ch, d, q)].append((run, 100 * (1 - n / 1000), rssi.mean(), rssi.std(), noise.mean()))
    return out


def main():
    data = load()
    rows = ["channel,distance_m,req_dBm,n_runs,loss_mean,loss_min,loss_max,"
            "rssi_mean,rssi_min,rssi_max,rssi_std_mean,noise_mean"]
    for (ch, d, q), v in sorted(data.items()):
        L = [x[1] for x in v]; R = [x[2] for x in v]
        rows.append(f"{ch},{d},{q},{len(v)},{np.mean(L):.2f},{min(L):.2f},{max(L):.2f},"
                    f"{np.mean(R):.2f},{min(R):.2f},{max(R):.2f},"
                    f"{np.mean([x[3] for x in v]):.2f},{np.mean([x[4] for x in v]):.2f}")
    STATS_OUT.write_text("\n".join(rows) + "\n")

    plt.rcParams.update({
        "font.family": "serif", "font.serif": FONT_FAMILY, "mathtext.fontset": "stix",
        "font.size": FONT_SIZE, "axes.labelsize": FONT_SIZE, "legend.fontsize": LEGEND_SIZE,
        "xtick.labelsize": TICK_SIZE, "ytick.labelsize": TICK_SIZE,
        "axes.linewidth": 0.6, "xtick.major.width": 0.6, "ytick.major.width": 0.6,
        "xtick.direction": "in", "ytick.direction": "in",
    })
    fig, axes = plt.subplots(2, 3, figsize=(FIG_WIDTH_MM / 25.4, FIG_HEIGHT_MM / 25.4),
                             sharex=True, sharey="row",
                             gridspec_kw={"height_ratios": HEIGHT_RATIO})
    for c, ch in enumerate(CHANNELS):
        ax_r, ax_l = axes[0, c], axes[1, c]
        for i, d in enumerate(DISTANCES):
            x = np.array(REQUESTS) + (i - 2.5) * 0.25          # small dodge
            R = [[v[2] for v in data[(ch, d, q)]] for q in REQUESTS]
            L = [[v[1] for v in data[(ch, d, q)]] for q in REQUESTS]
            rm = np.array([np.mean(r) for r in R]); lm = np.array([np.mean(l) for l in L])
            r_err = [rm - [min(r) for r in R], [max(r) for r in R] - rm]
            l_err = [lm - [min(l) for l in L], [max(l) for l in L] - lm]
            kw = dict(color=DIST_COLORS[i], marker=DIST_MARKERS[i], ms=MARKER_SIZE,
                      lw=LINE_WIDTH, capsize=CAPSIZE, elinewidth=0.5)
            ax_r.errorbar(x, rm, yerr=r_err, label=f"{d:g} m", **kw)
            ax_l.errorbar(x, lm, yerr=l_err, **kw)
        ax_r.set_title(f"CH{ch}", fontsize=FONT_SIZE, pad=2)
        ax_r.set_ylim(*RSSI_RANGE)
        ax_l.set_yscale("symlog", linthresh=1, linscale=0.6)
        ax_l.set_ylim(*LOSS_RANGE)
        ax_l.set_yticks(LOSS_TICKS)
        ax_l.set_yticklabels([str(t) for t in LOSS_TICKS])
        ax_l.minorticks_off()
        ax_l.set_xticks(REQUESTS)
        ax_l.set_xlabel("TX request (dBm)")
        for ax in (ax_r, ax_l):
            ax.grid(True, lw=0.3, color="#d9d9d9")
    axes[0, 0].set_ylabel("RSSI (dBm)")
    axes[1, 0].set_ylabel("Loss (%)")
    axes[0, 0].legend(loc="upper left", ncol=2, frameon=True, framealpha=0.9,
                      handlelength=1.4, columnspacing=0.6, borderpad=0.3, labelspacing=0.15)
    fig.tight_layout(pad=0.3, h_pad=0.3, w_pad=0.4)
    fig.savefig(OUT_FILE, dpi=DPI, pil_kwargs={"quality": 95})
    print("saved", OUT_FILE)


if __name__ == "__main__":
    main()
