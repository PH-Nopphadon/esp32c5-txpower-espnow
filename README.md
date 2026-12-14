# Requested versus Effective Transmit Power of the ESP32-C5 over ESP-NOW

Firmware, raw measurement data and plotting scripts for the paper

> T. Suangun, N. Phusam, A. Sangthong, B. Yana, N. Wongsin, C. Mahatthanajatuphat,
> "Requested versus Effective Transmit Power of the ESP32-C5 over ESP-NOW:
> Spectrum, Link Quality and Energy," ICISN 2027 (under review).

Corresponding author: Nopphadon Phusam (ph.nopphadon@gmail.com)

## Hardware and software

| Item | Details |
|---|---|
| Radio | ESP32-C5-WROOM-1U-N16R8 (u.FL connector), 2 boards (board 1, board 2) |
| Link | ESP-NOW broadcast, default rate (1 Mbps DSSS), 20 MHz, CH1 / CH6 / CH13, 62-byte packet every 10 ms |
| Antennas | R1, R2: dual-band (2.4/5 GHz) rubber monopoles, SMA |
| Instruments | Keysight N5225B VNA; Keysight N9322C spectrum analyzer; INA219 (0.1 Ω shunt) read by a second ESP32 |
| Toolchain | ESP-IDF v6.1.0, target `esp32c5` |

TX power is requested with `esp_wifi_set_max_tx_power()` as 4 × dBm (raw value).
The driver applies raw 8–80 unchanged, caps 81–84 at 80 and rejects values ≤ 0
(`ESP_ERR_INVALID_ARG`, previous setting kept); see `data/readback`.

## Repository layout

```
firmware/
  tx_power_readback/        set/get readback of every raw value (Sect. 3)
  tx_fixed_send_v2/         TX for spectrum and current: 8 requests, 60 s send,
                            LED off while sending (external RGB LED on GPIO8/9/10)
  tx_fixed_send_v2_ws2812/  same, LED = onboard WS2812 on GPIO27
  cs_tx_v2/, cs_rx_v2/      case study TX / RX (6 requests, 1000 packets each)
logger/
  pc_logger/                PC logger for cs_rx_v2 (CLI and tkinter GUI, 921600 baud)
  ina219/                   INA219 reader sketch (v3) and PC logger
data/
  antenna/      VNA S11/S21 (13, 24, 50 cm), gain table, make_fig02_antenna.py   -> Fig. 2
  cable_loss/   VNA S11/S21/S22 of the SMA cable and adapters (conducted path)
  readback/     readback log and CSV (raw sent, return code, raw read back)
  spectrum/     new tx1, new tx2: conducted spectra of board 1 / board 2
                new rx: spectra at 1 m (R1 on board 1, R2 on the analyzer) and TX off (NOC*)
                rms_check: RMS and max-hold cross-check on CH6, board 1
                make_fig03_tx_spectrum_v2.py -> Fig. 3, make_fig04_rx_spectrum_v2.py -> Fig. 4
  case_study/   one CSV per channel / distance / run, make_fig05_case_study_v2.py -> Fig. 5
  current/      INA219 records (one per request and channel), current_v3_summary.csv,
                energy_table.py -> Table 2
scripts/
  fig01_setup/  make_fig01_setup_v2.py and photos aaa-ddd.jpg -> Fig. 1
```

## Reproducing the figures and Table 2

Python 3 with `numpy`, `pandas`, `matplotlib`, `pillow` (and `pyserial` for the loggers).

```
cd data/antenna     && python make_fig02_antenna.py
cd data/spectrum    && python make_fig03_tx_spectrum_v2.py && python make_fig04_rx_spectrum_v2.py
cd data/case_study  && python make_fig05_case_study_v2.py     # also writes case_study_v2_stats.csv
cd data/current     && python energy_table.py                 # needs case_study_v2_stats.csv
cd scripts/fig01_setup && python make_fig01_setup_v2.py
```

## File formats

- **Spectrum (`*.CSV`)**: Keysight N9322C export; header with the analyzer settings, then
  `Trace Data` with frequency (Hz) and level (dBm per RBW). Names `<request>C<channel>.CSV`;
  `NOC<ch>[.n].CSV` = TX switched off. Channel power = sum over ±10 MHz of
  10^(P/10) · Δf / (1.06 · RBW).
- **Case study (`CS_CH<ch>_<d>m_run<r>_<order>_<date>.csv`)**: one row per received packet:
  `distance_m, channel, env, note, date_time, run, order, level, req_dBm, raw_applied, seq,
  tx_ts_us, rx_ts_us, inter_us, rssi, noise, rate, sig_len, ch, bb_format, rx_state`.
  Loss = 1 − (distinct `seq` 0–999) / 1000 per request.
- **Current (`<request>c<ch>.csv`)**: `t_us, raw, current_mA`, one INA219 sample per 0.54 ms.
  `no_power_send.csv` = board powered, not sending; `no_power_ch.csv` = additional idle record.

## Notes

- `data/case_study`: the CH6 3 m files with time stamps 135247 and 135415 are an incomplete
  repeat (no run 3) and are excluded by the script.
- `current_v3_summary.csv` also contains setup rows (sensor offset, LED test, a record with
  reversed sense wires) that have no TX burst; `energy_table.py` skips them.
- Absolute conducted levels are uncalibrated (see the paper); only relative levels are interpreted.

## License

Code: MIT License (`LICENSE`). Data and photos: CC BY 4.0 (`LICENSE-DATA`).
