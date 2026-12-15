"""
Fig. 3 (v2, review revision 2026-12-06) -- conducted TX spectra of the ESP32-C5
  3 rows (CH1, CH6, CH13) x 2 columns (board 1, board 2)
  Data: new measurement with identical analyzer settings for every file
        (N9322C, RBW 300 kHz, preamp off, att 10 dB, max hold, pos. peak)
        folders  "new tx1"  (board 1)  and  "new tx2"  (board 2)
        files  conducted/board<n>/cond_b<n>_ch<cc>_<request>.csv , e.g. cond_b1_ch06_p20dBm.csv
  Requests +20 ... +2 dBm: light-to-dark ramp of the channel colour.
  Requests 0 and -20 dBm (rejected by the driver -> stay at +2 dBm): gray dashed.
  Legend: 20 MHz channel power relative to the +20 dBm request.

Output: fig03_tx_spectrum_v2.jpg (122 mm wide, 400 dpi, Times New Roman)
        fig03_channel_power_v2.csv (absolute and relative channel power)
Usage : python make_fig03_tx_spectrum_v2.py
"""
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import to_rgb

# ============================== SETTINGS ==============================
HERE = Path(__file__).resolve().parent
BOARDS = [("board 1", HERE / "conducted" / "board1"), ("board 2", HERE / "conducted" / "board2")]
CHANNELS = ["CH1", "CH6", "CH13"]
OUT_FILE = HERE / "fig03_tx_spectrum_v2.jpg"
CP_OUT = HERE / "fig03_channel_power_v2.csv"

FIG_WIDTH_MM = 122
FIG_HEIGHT_MM = 125
DPI = 400
FONT_FAMILY = ["Times New Roman", "Times", "Liberation Serif", "DejaVu Serif"]
FONT_SIZE = 8
TICK_SIZE = 7
LEGEND_SIZE = 5.8

RBW_NOISE_FACTOR = 1.06
Y_RANGE = (-70, -30)          # PSD, dBm/MHz
HALF_SPAN_MHZ = 20
CHANNEL_BW_MHZ = 20

ACCEPTED = [20, 16, 12, 8, 4, 2]          # requests applied by the driver
REJECTED = [0, -20]                       # rejected -> previous (+2) stays
RAMP_WHITE_MIX = [0.0, 0.18, 0.36, 0.52, 0.66, 0.78]   # +20 ... +2

CH_FREQ_GHZ = {"CH1": 2.412, "CH6": 2.437, "CH13": 2.472}
CH_COLORS = {"CH1": "#d62728", "CH6": "#1f77b4", "CH13": "#9467bd"}
COLOR_REJ = "#8c8c8c"
COLOR_BAND = "#efefef"
LINE_WIDTH = 0.7
# =====================================================================


def read_trace(path):
    """N9322C CSV -> (freq_Hz, level_dBm_per_RBW, rbw_Hz). Frequency axis rebuilt from the header."""
    meta, data, in_data = {}, [], False
    for line in path.read_text(errors="ignore").splitlines():
        p = line.split(",")
        if in_data:
            try:
                data.append(float(p[1]))
            except (ValueError, IndexError):
                pass
        elif p[0] == "Trace Data":
            in_data = True
        elif len(p) > 1:
            meta[p[0]] = p[1]
    n = int(float(meta["Number of Points"]))
    f = np.linspace(float(meta["Start Frequency"]), float(meta["Stop Frequency"]), n)
    return f, np.array(data[:n]), float(meta["RBW"])


def channel_power(f, p, fc, rbw):
    m = np.abs(f - fc) <= CHANNEL_BW_MHZ * 1e6 / 2
    return 10 * np.log10(np.sum(10 ** (p[m] / 10)) * (f[1] - f[0]) / (rbw * RBW_NOISE_FACTOR))


def ramp(color, mix):
    r, g, b = to_rgb(color)
    return (r + (1 - r) * mix, g + (1 - g) * mix, b + (1 - b) * mix)


def req_tag(s):
    """request in dBm -> file tag, e.g. 20 -> p20dBm, 2 -> p02dBm, -20 -> m20dBm"""
    return ("p" if s >= 0 else "m") + f"{abs(s):02d}dBm"


def req_name(s):
    return f"{s:+d}" if s != 0 else "0"


def fmt(v):
    return f"{v:+.1f}".replace("-", "−")


def main():
    plt.rcParams.update({
        "font.family": "serif", "font.serif": FONT_FAMILY, "mathtext.fontset": "stix",
        "font.size": FONT_SIZE, "axes.labelsize": FONT_SIZE, "legend.fontsize": LEGEND_SIZE,
        "xtick.labelsize": TICK_SIZE, "ytick.labelsize": TICK_SIZE,
        "axes.linewidth": 0.6, "xtick.major.width": 0.6, "ytick.major.width": 0.6,
        "xtick.direction": "in", "ytick.direction": "in",
        "axes.grid": True, "grid.color": "#e6e6e6", "grid.linewidth": 0.5,
    })
    fig, axes = plt.subplots(len(CHANNELS), len(BOARDS), sharey=True,
                             figsize=(FIG_WIDTH_MM / 25.4, FIG_HEIGHT_MM / 25.4))
    rows = ["board,channel,request_dBm,channel_power_dBm,relative_dB"]
    k = 0
    for r, ch in enumerate(CHANNELS):
        fc = CH_FREQ_GHZ[ch] * 1e9
        for c, (board, folder) in enumerate(BOARDS):
            ax = axes[r, c]
            ax.axvspan((fc - CHANNEL_BW_MHZ * 5e5) / 1e9, (fc + CHANNEL_BW_MHZ * 5e5) / 1e9,
                       color=COLOR_BAND, lw=0, zorder=0)
            cp = {}
            traces = {}
            for s in ACCEPTED + REJECTED:
                f, p, rbw = read_trace(folder / f"cond_b{board[-1]}_ch{int(ch[2:]):02d}_{req_tag(s)}.csv")
                cp[s] = channel_power(f, p, fc, rbw)
                traces[s] = (f / 1e9, p - 10 * np.log10(rbw * RBW_NOISE_FACTOR / 1e6))
            ref = cp[20]
            for s, mix in zip(ACCEPTED, RAMP_WHITE_MIX):
                ax.plot(*traces[s], color=ramp(CH_COLORS[ch], mix), lw=LINE_WIDTH, zorder=3,
                        label=f"{req_name(s)}: {fmt(cp[s] - ref)} dB")
            for s, ls in zip(REJECTED, ["--", ":"]):
                ax.plot(*traces[s], color=COLOR_REJ, lw=LINE_WIDTH, ls=ls, zorder=2,
                        label=f"{req_name(s)}*: {fmt(cp[s] - ref)} dB")
            for s in ACCEPTED + REJECTED:
                rows.append(f"{board},{ch},{s},{cp[s]:.2f},{cp[s] - ref:.2f}")

            ax.set_xlim((fc - HALF_SPAN_MHZ * 1e6) / 1e9, (fc + HALF_SPAN_MHZ * 1e6) / 1e9)
            ax.set_xticks(np.round(fc / 1e9 + np.arange(-0.02, 0.0201, 0.01), 3))
            ax.set_ylim(*Y_RANGE)
            if c == 0:
                ax.set_ylabel("PSD (dBm/MHz)")
            if r == len(CHANNELS) - 1:
                ax.set_xlabel("Frequency (GHz)")
            ax.text(0.02, 0.96, f"({'abcdef'[k]}) {ch}, {board}", transform=ax.transAxes,
                    ha="left", va="top", fontsize=FONT_SIZE, fontweight="bold")
            ax.text(0.02, 0.83, f"+20 dBm: {fmt(ref)} dBm", transform=ax.transAxes,
                    ha="left", va="top", fontsize=LEGEND_SIZE)
            ax.legend(loc="upper right", ncol=1, frameon=True, framealpha=0.85, edgecolor="none",
                      handlelength=1.4, handletextpad=0.4, labelspacing=0.1, borderpad=0.25,
                      borderaxespad=0.15)
            k += 1
    fig.tight_layout(pad=0.3, h_pad=0.4, w_pad=0.4)
    fig.savefig(OUT_FILE, dpi=DPI, pil_kwargs={"quality": 95})
    CP_OUT.write_text("\n".join(rows) + "\n")
    print(f"saved {OUT_FILE}\nsaved {CP_OUT}")


if __name__ == "__main__":
    main()
