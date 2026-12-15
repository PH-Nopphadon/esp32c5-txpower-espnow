"""
Fig. 2 -- Antenna characterization (W1 / W2 rubber monopoles)
  (a) |S11| of R1 and R2 and |S21| between R1 and R2 (one distance), 2.2-2.7 GHz
  (b) Realized gain vs frequency: ONE line = mean of 13 / 24 / 50 cm,
      shaded band = +/- 1 std across the three distances

Input : antenna_s_param_gain_2p2_2p7GHz.csv
        columns: freq_GHz, S11_R1_dB, S11_R2_dB,
                 S21_13cm_dB, S21_24cm_dB, S21_50cm_dB,
                 Gain_13cm_dBi, Gain_24cm_dBi, Gain_50cm_dBi
Output: fig02_antenna.jpg  (122 mm x 45 mm, 400 dpi, Times New Roman)

Usage : python make_fig02_antenna.py
Edit the SETTINGS block below to change size, colors, ranges or labels.
"""
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
import numpy as np
import pandas as pd

# ============================== SETTINGS ==============================
HERE = Path(__file__).resolve().parent
CSV_FILE = HERE / "antenna_s_param_gain_2p2_2p7GHz.csv"
OUT_FILE = HERE / "fig02_antenna.jpg"

FIG_WIDTH_MM = 122          # LNCS text width
FIG_HEIGHT_MM = 45
DPI = 400

FONT_FAMILY = ["Times New Roman", "Times", "Liberation Serif", "DejaVu Serif"]
FONT_SIZE = 8               # labels, legend
TICK_SIZE = 7               # tick numbers

FREQ_RANGE = (2.2, 2.7)     # GHz, x-axis of both panels
S11_RANGE = (-50, 0)        # dB, y-axis of panel (a) (S11 and S21)
GAIN_RANGE = (-6, 4)        # dBi

S21_COLUMN = "S21_24cm_dB"    # the ONE S21 curve shown in (a)
S21_LABEL = r"$|S_{21}|$"
GAIN_COLUMNS = ["Gain_24cm_dBi"]  #"Gain_13cm_dBi", "Gain_50cm_dBi",
SHOW_STD_BAND = True

CHANNELS = {"CH1": 2.412, "CH6": 2.437, "CH13": 2.472}   # GHz
CH_COLORS = {
    "CH1": "#d62728",    # แดง (Crimson Red)
    "CH6": "#1f77b4",    # น้ำเงิน (Steel Blue)
    "CH13": "#9467bd",   # ม่วง (Purple)
}
WIFI_BAND = (2.400, 2.4835)                              # GHz

COLOR_W1 = "#257de0"        # blue
COLOR_W2 = "#f47230"        # orange
COLOR_GAIN = "#1b7837"      # green
COLOR_S21 = "#1b7837"       # same green: gain is derived from this S21
COLOR_BAND = "#d9d9d9"      # Wi-Fi band shading
LINE_WIDTH = 1.1
MARKER_EVERY = 5            # data spacing for line symbols (every 50 MHz)
MARKER_SIZE_LINE = 3.8      # symbol size on curves
# =====================================================================


def mm_to_inch(mm):
    return mm / 25.4


def setup_style():
    plt.rcParams.update({
        "font.family": "serif",
        "font.serif": FONT_FAMILY,
        "mathtext.fontset": "stix",          # Times-like math
        "font.size": FONT_SIZE,
        "axes.labelsize": FONT_SIZE,
        "legend.fontsize": FONT_SIZE - 1,
        "xtick.labelsize": TICK_SIZE,
        "ytick.labelsize": TICK_SIZE,
        "axes.linewidth": 0.6,
        "xtick.major.width": 0.6,
        "ytick.major.width": 0.6,
        "xtick.direction": "in",
        "ytick.direction": "in",
        "axes.grid": True,
        "grid.color": "#e6e6e6",
        "grid.linewidth": 0.5,
    })


def decorate(ax):
    """Wi-Fi band shading and CH1/CH6/CH13 marker lines."""
    ax.axvspan(*WIFI_BAND, color=COLOR_BAND, alpha=0.5, lw=0, zorder=0)
    for name, f in CHANNELS.items():
        ax.axvline(f, color=CH_COLORS[name], lw=0.75, ls="--", alpha=0.85, zorder=1)
    ax.set_xlim(*FREQ_RANGE)
    ax.set_xlabel("Frequency (GHz)")


def main():
    df = pd.read_csv(CSV_FILE)
    f = df["freq_GHz"].to_numpy()
    gains = df[GAIN_COLUMNS].to_numpy()
    g_mean = gains.mean(axis=1)
    g_std = (gains.std(axis=1, ddof=1) if gains.shape[1] > 1
             else np.zeros(len(g_mean)))

    setup_style()
    fig, (ax_a, ax_b) = plt.subplots(
        1, 2, figsize=(mm_to_inch(FIG_WIDTH_MM), mm_to_inch(FIG_HEIGHT_MM)))

    # ---------------- (a) S11 + S21 ----------------
    decorate(ax_a)
    ax_a.plot(f, df["S11_R1_dB"], color=COLOR_W1, lw=LINE_WIDTH,
              marker="o", markevery=(0, MARKER_EVERY), ms=MARKER_SIZE_LINE,
              mec="white", mew=0.5, label=r"$|S_{11}|$ R1")
    ax_a.plot(f, df["S11_R2_dB"], color=COLOR_W2, lw=LINE_WIDTH, ls="--",
              marker="s", markevery=(2, MARKER_EVERY), ms=MARKER_SIZE_LINE,
              mec="white", mew=0.5, label=r"$|S_{11}|$ R2")
    ax_a.plot(f, df[S21_COLUMN], color=COLOR_S21, lw=LINE_WIDTH, ls="-.",
              marker="^", markevery=(4, MARKER_EVERY), ms=MARKER_SIZE_LINE,
              mec="white", mew=0.5, label=S21_LABEL)
    ax_a.axhline(-10, color="black", lw=0.7, ls="--", zorder=1)
    ax_a.set_ylim(*S11_RANGE)
    ax_a.set_ylabel("Magnitude (dB)")
    ax_a.legend(loc="lower left", frameon=False, handlelength=1.8,
                labelspacing=0.25, borderaxespad=0.3)

    # ---------------- (b) Gain ----------------
    decorate(ax_b)
    #if SHOW_STD_BAND:
        #ax_b.fill_between(f, g_mean - g_std, g_mean + g_std,
         #                 color=COLOR_GAIN, alpha=0.15, lw=0,
          #                label=r"$\pm1\sigma$ (13/24/50 cm)")
    ax_b.plot(f, g_mean, color=COLOR_GAIN, lw=LINE_WIDTH,
              marker="d", markevery=MARKER_EVERY, ms=MARKER_SIZE_LINE,
              mec="white", mew=0.5, label="Meas. gain")
    ax_b.axhline(0, color="black", lw=0.5, zorder=1)
    ax_b.set_ylim(*GAIN_RANGE)
    ax_b.set_ylabel("Realized gain (dBi)")

    # value markers at CH1 / CH6 / CH13 + legend box with colored bullet dots
    ch_handles = []
    for name, fc in CHANNELS.items():
        g = np.interp(fc, f, g_mean)
        col = CH_COLORS[name]
        ax_b.plot(fc, g, "o", ms=4.2, color=col, mec="white", mew=0.8, zorder=4)
        label_text = f"{name}: {g:+.1f} dBi".replace("-", "\u2212")
        ch_handles.append(
            Line2D([0], [0], marker="o", color="none",
                   markerfacecolor=col, markeredgecolor="white", markeredgewidth=0.5,
                   markersize=4.5, label=label_text)
        )

    # First legend: gain line (lower left)
    leg_gain = ax_b.legend(loc="lower left", frameon=False, handlelength=1.8)
    ax_b.add_artist(leg_gain)

    # Second legend: CH values with colored dots (upper right)
    ax_b.legend(handles=ch_handles, loc="upper right", frameon=True,
                framealpha=0.1, edgecolor="#cccccc", fontsize=6,
                handletextpad=0.3, borderpad=0.35, labelspacing=0.3)

    # panel labels
    for ax, lab in ((ax_a, "(a)"), (ax_b, "(b)")):
        ax.text(0.02, 0.97, lab, transform=ax.transAxes, ha="left",
                va="top", fontsize=FONT_SIZE, fontweight="bold")

    fig.tight_layout(pad=0.3, w_pad=1.2)
    fig.savefig(OUT_FILE, dpi=DPI, pil_kwargs={"quality": 95})
    print(f"saved {OUT_FILE}")
    for name, fc in CHANNELS.items():
        print(f"{name}: S11 R1 {np.interp(fc, f, df['S11_R1_dB']):6.1f} dB, "
              f"R2 {np.interp(fc, f, df['S11_R2_dB']):6.1f} dB, "
              f"S21 {np.interp(fc, f, df[S21_COLUMN]):6.1f} dB, "
              f"gain {np.interp(fc, f, g_mean):+.2f} +/- "
              f"{np.interp(fc, f, g_std):.2f} dBi")


if __name__ == "__main__":
    main()
