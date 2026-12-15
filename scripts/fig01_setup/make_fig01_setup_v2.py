"""
Fig. 1 (v2, review revision 2026-12-06) -- Measurement setup
  (a) measurement flow: 6 steps with instrument, outputs, research question and photo
  (b) antennas R1, R2 with the VNA          (photo v2_b_vna.jpg)
  (c) conducted TX power                    (photo v2_c_conducted.jpg)
  (d) received power and ambient at 1 m     (photo v2_d_rx1m.jpg)
  (e) case-study link test, 0.5-3 m         (photo v2_e_case.jpg)
Photos: two rows, (b)+(c) and (d)+(e), each row scaled to the full width, no crop.
Output: fig01_setup_v2.jpg (122 mm wide, 400 dpi, Times New Roman)
Usage : python make_fig01_setup_v2.py
"""
from pathlib import Path

import matplotlib.pyplot as plt
from matplotlib.patches import Circle, FancyArrowPatch, FancyBboxPatch
from PIL import Image

# ============================== SETTINGS ==============================
HERE = Path(__file__).resolve().parent
OUT_FILE = HERE / "fig01_setup_v2.jpg"

FIG_WIDTH_MM = 122
DIAGRAM_HEIGHT_MM = 40
GAP_MM = 1.5
DPI = 400
FONT_FAMILY = ["Times New Roman", "Times", "Liberation Serif", "DejaVu Serif"]
FONT_SIZE = 10            # panel letters
TITLE_SIZE = 8      # step titles
TEXT_SIZE = 7.5          # step details
PHOTO_LABEL_SIZE = 10

PHOTO_ROWS = [
    [("photo_b_vna.jpg", "VNA, R1–R2"), ("photo_c_conducted.jpg", "Conducted")],
    [("photo_d_rx1m.jpg", "RX at 1 m"), ("photo_e_case_study.jpg", "Case study 0.5–3 m")],
]

BANNER = ("ESP32-C5 TX  ·  ESP-NOW broadcast  ·  CH1, 6, 13  ·  "
          "62-byte packet every 10 ms")
# (number, title, detail line 1, detail line 2, output line, lab instrument?)
STEPS = [
    (1, "Antenna gain", "VNA N5225B, R1–R2", "S21 at 13, 24, 50 cm",
     "→ Fig. 2 · RQ2 · (b)", True),
    (2, "Driver readback", "set/get_max_tx_power()", "raw 8–84, 0.25 dB steps",
     "valid 2–20 dBm · RQ1", False),
    (3, "Conducted TX power", "N9322C via SMA cable", "2 boards, 8 requests, RMS check",
     "→ Fig. 3 · RQ1 · (c)", True),
    (4, "Received power, ambient", "R1 → R2 at 1 m, N9322C", "8 requests + TX off",
     "→ Fig. 4 · RQ2 · (d)", True),
    (5, "Case study", "ESP32-C5 RX + PC logger", "0.5–3 m, 6 requests, 3 runs",
     "RSSI, loss → Fig. 5 · RQ3 · (e)", False),
    (6, "Energy per packet", "INA219 on 5 V input", "1.85 kS/s, loss from step 5",
     "→ Table 2 · RQ4", False),
]
COLOR_LAB = "#e8eef7"     # steps with laboratory instruments
COLOR_ESP = "#ffffff"     # steps with the ESP32 boards
COLOR_BANNER = "#f3f3f3"
COLOR_EDGE = "#333333"
COLOR_NUM = "#1f3b73"
# geometry of panel (a), mm
BOX_W, BOX_H = 35.0, 14.0
X_LEFT, X_GAP = 2.5, 6.5
Y_TOP, Y_BOT = 19.5, 1.0
BANNER_Y, BANNER_H = 35.0, 4.2
# =====================================================================


def mm_to_inch(mm):
    return mm / 25.4


def draw_step(ax, x, y, step):
    num, title, d1, d2, out, lab = step
    ax.add_patch(FancyBboxPatch((x, y), BOX_W, BOX_H,
                                boxstyle="round,pad=0,rounding_size=1.0",
                                fc=COLOR_LAB if lab else COLOR_ESP, ec=COLOR_EDGE, lw=0.5))
    cx, cy = x + 2.6, y + BOX_H - 2.6
    ax.add_patch(Circle((cx, cy), 1.75, fc=COLOR_NUM, ec="none"))
    ax.text(cx, cy - 0.05, str(num), ha="center", va="center", color="white",
            fontsize=TITLE_SIZE - 0.6, fontweight="bold")
    ax.text(x + 5.2, cy, title, ha="left", va="center", fontsize=TITLE_SIZE,
            fontweight="bold")
    ax.text(x + BOX_W / 2, y + 7.4, d1, ha="center", va="center", fontsize=TEXT_SIZE)
    ax.text(x + BOX_W / 2, y + 4.9, d2, ha="center", va="center", fontsize=TEXT_SIZE)
    ax.text(x + BOX_W / 2, y + 2.0, out, ha="center", va="center", fontsize=TEXT_SIZE,
            style="italic")


def arrow(ax, p0, p1):
    ax.add_patch(FancyArrowPatch(p0, p1, arrowstyle="-|>", mutation_scale=6,
                                 lw=0.7, color=COLOR_EDGE, shrinkA=0, shrinkB=0))


def draw_diagram(ax):
    ax.set_xlim(0, FIG_WIDTH_MM)
    ax.set_ylim(0, DIAGRAM_HEIGHT_MM)
    ax.axis("off")
    xs = [X_LEFT + i * (BOX_W + X_GAP) for i in range(3)]
    # banner
    bx = xs[0] + 5.0                       # leave room for the "(a)" label
    bw = xs[2] + BOX_W - bx
    ax.add_patch(FancyBboxPatch((bx, BANNER_Y), bw, BANNER_H,
                                boxstyle="round,pad=0,rounding_size=1.0",
                                fc=COLOR_BANNER, ec=COLOR_EDGE, lw=0.5))
    ax.text(bx + bw / 2, BANNER_Y + BANNER_H / 2, BANNER, ha="center", va="center",
            fontsize=TEXT_SIZE + 0.3)
    # top row 1-2-3 (left to right), bottom row 4-5-6 (right to left)
    pos = {1: (xs[0], Y_TOP), 2: (xs[1], Y_TOP), 3: (xs[2], Y_TOP),
           4: (xs[2], Y_BOT), 5: (xs[1], Y_BOT), 6: (xs[0], Y_BOT)}
    for st in STEPS:
        draw_step(ax, *pos[st[0]], st)
    ym_t, ym_b = Y_TOP + BOX_H / 2, Y_BOT + BOX_H / 2
    arrow(ax, (xs[0] + BOX_W, ym_t), (xs[1], ym_t))
    arrow(ax, (xs[1] + BOX_W, ym_t), (xs[2], ym_t))
    arrow(ax, (xs[2] + BOX_W / 2, Y_TOP), (xs[2] + BOX_W / 2, Y_BOT + BOX_H))
    arrow(ax, (xs[2], ym_b), (xs[1] + BOX_W, ym_b))
    arrow(ax, (xs[1], ym_b), (xs[0] + BOX_W, ym_b))
    ax.text(0.2, DIAGRAM_HEIGHT_MM - 0.2, "(a)", ha="left", va="top",
            fontsize=FONT_SIZE, fontweight="bold")


def main():
    plt.rcParams.update({"font.family": "serif", "font.serif": FONT_FAMILY,
                         "mathtext.fontset": "stix", "font.size": FONT_SIZE})
    rows = [[(Image.open(HERE / f).convert("RGB"), lab) for f, lab in r] for r in PHOTO_ROWS]
    usable = FIG_WIDTH_MM - GAP_MM
    row_h = [usable / sum(im.width / im.height for im, _ in r) for r in rows]
    fig_h = DIAGRAM_HEIGHT_MM + GAP_MM + sum(row_h) + GAP_MM
    fig = plt.figure(figsize=(mm_to_inch(FIG_WIDTH_MM), mm_to_inch(fig_h)))
    ax_d = fig.add_axes([0, (fig_h - DIAGRAM_HEIGHT_MM) / fig_h, 1, DIAGRAM_HEIGHT_MM / fig_h])
    draw_diagram(ax_d)
    letter = iter("bcde")
    y_top = fig_h - DIAGRAM_HEIGHT_MM - GAP_MM
    for r, h in zip(rows, row_h):
        y = y_top - h
        x = 0.0
        for im, lab in r:
            w = im.width / im.height * h
            ax = fig.add_axes([x / FIG_WIDTH_MM, y / fig_h, w / FIG_WIDTH_MM, h / fig_h])
            ax.imshow(im)
            ax.set_axis_off()
            ax.text(0.015, 0.975, f"({next(letter)})", transform=ax.transAxes, ha="left",
                    va="top", fontsize=FONT_SIZE, fontweight="bold",
                    bbox=dict(fc="white", ec="none", alpha=0.85, pad=0.8))
            ax.text(0.5, 0.02, lab, transform=ax.transAxes, ha="center", va="bottom",
                    fontsize=PHOTO_LABEL_SIZE,
                    bbox=dict(fc="white", ec="none", alpha=0.85, pad=0.6))
            x += w + GAP_MM
        y_top = y - GAP_MM
    fig.savefig(OUT_FILE, dpi=DPI, pil_kwargs={"quality": 95})
    print(f"saved {OUT_FILE}  ({FIG_WIDTH_MM} x {fig_h:.1f} mm)")


if __name__ == "__main__":
    main()
