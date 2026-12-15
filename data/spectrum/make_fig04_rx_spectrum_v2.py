"""
Fig. 4 (v2, review revision 2026-12-06) -- received spectra at 1 m and ambient interference
  1 row x 3 columns: (a) CH1, (b) CH6, (c) CH13
  Data: ONLY the folder "new rx" (N9322C, RBW 300 kHz, preamp off, att 10 dB,
        max hold, pos. peak; R1 on the TX, R2 on the analyzer, 1 m)
        <request>C<channel>.CSV  for +20, +16, +12, +8, +4, +2, 0, -20 dBm
        ambient (TX off), one run per channel: NOC1.CSV, NOC6.1.CSV, NOC13.1.CSV
        (backups +16C1000.CSV / +20C1000.CSV are not used)
  Accepted requests +20 ... +2: ramp of the channel colour (dark -> light).
  Rejected 0 and -20 (output stays at +2 dBm): gray dashed / dotted.
  Ambient: black dashed. Legend: absolute 20 MHz channel power.

Output: fig04_rx_spectrum_v2.jpg (122 mm wide, 400 dpi), fig04_rx_channel_power_v2.csv
Usage : python make_fig04_rx_spectrum_v2.py
"""
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import to_rgb

# ============================== SETTINGS ==============================
HERE = Path(__file__).resolve().parent
FOLDER = HERE / "received_1m"
AMB_FOLDER = HERE / "ambient_1m"
OUT_FILE = HERE / "fig04_rx_spectrum_v2.jpg"
CP_OUT = HERE / "fig04_rx_channel_power_v2.csv"
CHANNELS = ["1", "6", "13"]
AMBIENT_FILE = {"1": "ambient_ch01_run1.csv", "6": "ambient_ch06_run2.csv", "13": "ambient_ch13_run2.csv"}

FIG_WIDTH_MM = 122
FIG_HEIGHT_MM = 58
DPI = 400
FONT_FAMILY = ["Times New Roman", "Times", "Liberation Serif", "DejaVu Serif"]
FONT_SIZE = 8
TICK_SIZE = 7
LEGEND_SIZE = 4.9
RBW_NOISE_FACTOR = 1.06
CHANNEL_BW_HZ = 22e6                # 802.11b occupied bandwidth
HALF_SPAN_MHZ = 20
Y_RANGE = (-70, -20)          # PSD, dBm/MHz
LINE_WIDTH = 0.6

ACCEPTED = [20, 16, 12, 8, 4, 2]
REJECTED = [0, -20]
RAMP_WHITE_MIX = [0.0, 0.18, 0.36, 0.52, 0.66, 0.78]
CH_FREQ_HZ = {"1": 2.412e9, "6": 2.437e9, "13": 2.472e9}
CH_COLORS = {"1": "#d62728", "6": "#1f77b4", "13": "#9467bd"}
COLOR_REJ = "#8c8c8c"
COLOR_AMB = "#000000"
# =====================================================================


def read_trace(path):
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
    m = np.abs(f - fc) <= CHANNEL_BW_HZ / 2
    return 10 * np.log10(np.sum(10 ** (p[m] / 10)) * (f[1] - f[0]) / (rbw * RBW_NOISE_FACTOR))


def psd_offset(rbw):
    return -10 * np.log10(rbw * RBW_NOISE_FACTOR / 1e6)


def ramp(color, mix):
    r, g, b = to_rgb(color)
    return (r + (1 - r) * mix, g + (1 - g) * mix, b + (1 - b) * mix)


def req_tag(s):
    """request in dBm -> file tag, e.g. 20 -> p20dBm, 2 -> p02dBm, -20 -> m20dBm"""
    return ("p" if s >= 0 else "m") + f"{abs(s):02d}dBm"


def req_name(s):
    return f"{s:+d}" if s != 0 else "0"


def fmt(v):
    return f"{v:.1f}".replace("-", "−")


def main():
    plt.rcParams.update({
        "font.family": "serif", "font.serif": FONT_FAMILY, "mathtext.fontset": "stix",
        "font.size": FONT_SIZE, "axes.labelsize": FONT_SIZE, "legend.fontsize": LEGEND_SIZE,
        "xtick.labelsize": TICK_SIZE, "ytick.labelsize": TICK_SIZE,
        "axes.linewidth": 0.6, "xtick.major.width": 0.6, "ytick.major.width": 0.6,
        "xtick.direction": "in", "ytick.direction": "in",
    })
    fig, axes = plt.subplots(1, 3, figsize=(FIG_WIDTH_MM / 25.4, FIG_HEIGHT_MM / 25.4),
                             sharey=True)
    rows = ["channel,trace,file,channel_power_dBm,minus_ambient_dB"]
    for k, (ch, ax) in enumerate(zip(CHANNELS, axes)):
        fc = CH_FREQ_HZ[ch]
        ax.axvspan(-CHANNEL_BW_HZ / 2e6, CHANNEL_BW_HZ / 2e6, color="#f2f2f2", zorder=0)
        fa, pa, rbwa = read_trace(AMB_FOLDER / AMBIENT_FILE[ch])
        amb = channel_power(fa, pa, fc, rbwa)
        traces = [(s, ramp(CH_COLORS[ch], RAMP_WHITE_MIX[i]), "-", f"{req_name(s)}")
                  for i, s in enumerate(ACCEPTED)]
        traces += [(s, COLOR_REJ, ls, f"{req_name(s)}*")
                   for s, ls in zip(REJECTED, ["--", ":"])]
        for s, col, ls, lab in traces:
            fn = f"rx1m_b1_ch{int(ch):02d}_{req_tag(s)}.csv"
            f, p, rbw = read_trace(FOLDER / fn)
            cp = channel_power(f, p, fc, rbw)
            rows.append(f"CH{ch},{req_name(s)},{fn},{cp:.2f},{cp - amb:.2f}")
            ax.plot((f - fc) / 1e6, p + psd_offset(rbw), ls, color=col, lw=LINE_WIDTH,
                    label=f"{lab}: {fmt(cp)}")
        rows.append(f"CH{ch},ambient,{AMBIENT_FILE[ch]},{amb:.2f},0")
        ax.plot((fa - fc) / 1e6, pa + psd_offset(rbwa), "--", color=COLOR_AMB, lw=0.8,
                label=f"TX off: {fmt(amb)}", zorder=5)
        ax.set_title(f"({'abc'[k]}) CH{ch}", fontsize=FONT_SIZE - 1, pad=2)
        ax.set_xlim(-HALF_SPAN_MHZ, HALF_SPAN_MHZ)
        ax.set_ylim(*Y_RANGE)
        ax.grid(True, lw=0.3, color="#d9d9d9")
        ax.legend(loc="upper center", ncol=2, frameon=True, framealpha=0.9,
                  title="channel power (dBm)", title_fontsize=LEGEND_SIZE,
                  handlelength=1.3, columnspacing=0.5, borderpad=0.3, labelspacing=0.1,
                  handletextpad=0.3)
        ax.set_xticks([-15, 0, 15])
        ax.set_xlabel("Offset (MHz)")
    axes[0].set_ylabel("PSD (dBm/MHz)")
    fig.tight_layout(pad=0.3, w_pad=0.4)
    fig.savefig(OUT_FILE, dpi=DPI, pil_kwargs={"quality": 95})
    CP_OUT.write_text("\n".join(rows) + "\n")
    print("saved", OUT_FILE)
    print("\n".join(rows))


if __name__ == "__main__":
    main()
