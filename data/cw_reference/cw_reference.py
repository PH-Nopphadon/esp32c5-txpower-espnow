"""
CW reference check of the measurement chain (Keysight N9310A -> cable -> Keysight N9322C).

Files : cw_<path>_ch<cc>_gen_<level>.csv
        path = smacable     : generator -> blue SMA cable (female-female) -> analyzer
               ufl_pigtail  : generator -> u.FL-to-SMA pigtail of the type used on the
                              board (SMA male-male) + two SMA female-female adapters -> analyzer
        level = generator setting p20dBm / p00dBm / m20dBm, CW at the channel centre
Analyzer: 40 MHz span, 300 kHz RBW, 20 dB attenuation, preamp off, clear write, pos. peak.
Reference: generator 0 dBm connected through N-to-SMA adapters and an SMA male-male
           adapter only read -7.4 dBm on the marker (no file saved); this common offset
           is subtracted to obtain the loss of each path.
Output: printed table (peak level, channel power over 22 MHz, loss per path, linearity).
"""
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent
REF_DIRECT_DBM = -7.4                 # generator 0 dBm, direct (adapters only)
FC = {1: 2.412e9, 6: 2.437e9, 13: 2.472e9}


def read_trace(path):
    meta, data, on = {}, [], False
    for line in path.read_text(errors="ignore").splitlines():
        p = line.split(",")
        if on:
            try:
                data.append(float(p[1]))
            except (ValueError, IndexError):
                pass
        elif p[0] == "Trace Data":
            on = True
        elif len(p) > 1:
            meta[p[0]] = p[1]
    n = int(float(meta["Number of Points"]))
    f = np.linspace(float(meta["Start Frequency"]), float(meta["Stop Frequency"]), n)
    return f, np.array(data[:n]), float(meta["RBW"])


def channel_power(f, p, fc, rbw, bw=22e6):
    m = np.abs(f - fc) <= bw / 2
    return 10 * np.log10(np.sum(10 ** (p[m] / 10)) * (f[1] - f[0]) / (rbw * 1.06))


levels = {"p20dBm": 20, "p00dBm": 0, "m20dBm": -20}
print("path         ch  gen   peak    CP22   CP-peak  loss_vs_ref")
res = {}
for path in ("smacable", "ufl_pigtail"):
    for ch in (1, 6, 13):
        for tag, g in levels.items():
            f, p, rbw = read_trace(HERE / f"cw_{path}_ch{ch:02d}_gen_{tag}.csv")
            pk, c = p.max(), channel_power(f, p, FC[ch], rbw)
            res[(path, ch, g)] = pk
            print(f"{path:12s} {ch:2d} {g:+4d} {pk:7.2f} {c:7.2f} {c - pk:7.2f} "
                  f"{(g + REF_DIRECT_DBM) - pk:8.2f}")
print("\nlinearity (dB per 20 dB step):")
for path in ("smacable", "ufl_pigtail"):
    for ch in (1, 6, 13):
        print(path, ch, round(res[(path, ch, 20)] - res[(path, ch, 0)], 2),
              round(res[(path, ch, 0)] - res[(path, ch, -20)], 2))
