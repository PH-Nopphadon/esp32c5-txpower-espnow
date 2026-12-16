# Evaluating Requested versus Effective Transmit Power, Link Quality, and Energy Efficiency of the ESP32-C5 over ESP-NOW

Firmware, raw measurement data and plotting scripts for the paper

> N. Phusam, A. Sangthong, B. Yana, N. Wongsin, C. Mahatthanajatuphat, N. Chudpooti,
> T. Suangun, "Evaluating Requested versus Effective Transmit Power, Link Quality,
> and Energy Efficiency of the ESP32-C5 over ESP-NOW," ICISN 2027 (under review).

Corresponding author: Thanakarn Suangun (thanakarn.su@up.ac.th)

## Hardware and software

| Item | Details |
|---|---|
| Radio | ESP32-C5-WROOM-1U-N16R8 (u.FL connector), 2 boards (board 1, board 2) |
| Link | ESP-NOW broadcast, default rate (1 Mbps DSSS), 20 MHz, CH1 / CH6 / CH13, 62-byte packet every 10 ms |
| Antennas | R1, R2: dual-band (2.4/5 GHz) rubber monopoles, SMA |
| Instruments | Keysight N5225B VNA; Keysight N9322C spectrum analyzer; Keysight N9310A signal generator (CW reference); INA219 (0.1 Ω shunt) read by a second ESP32 |
| Toolchain | ESP-IDF v6.1.0, target `esp32c5` |
| Defaults | power save `WIFI_PS_MIN_MODEM` (inactive, no AP connection), country code 01; send status of `esp_now_send()` not logged |

TX power is requested with `esp_wifi_set_max_tx_power()` as 4 × dBm (raw value).
The driver applies raw 8–80 unchanged, caps 81–84 at 80 and rejects values ≤ 0
(`ESP_ERR_INVALID_ARG`, previous setting kept); raw values 1–7 were not tested; see `data/readback`.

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
  file_index.csv            new file name -> original name at measurement time
  antenna/                  VNA S11 of R1, R2 and S21 R1-R2 at 13/24/50 cm, gain table   -> Fig. 2
  cable_loss/               VNA S11/S21/S22 of the SMA cable and adapters
  cw_reference/             CW from a Keysight N9310A through the SMA cable and through a
                            u.FL pigtail of the same model as on the board (two SMA adapters):
                            analyzer linearity, pigtail loss, cw_reference.py
  readback/                 readback results (CSV) and serial log
  spectrum/
    conducted/board1, board2  conducted spectra, 8 requests x 3 channels   -> Fig. 3
    received_1m/              spectra at 1 m, R1 on board 1, R2 on the analyzer -> Fig. 4
    ambient_1m/               same position, TX switched off (2-3 runs per channel)
    rms_check/                RMS and max-hold cross-check, board 1, CH6
  case_study/               one CSV per channel / distance / run              -> Fig. 5
    excluded_incomplete_repeat/  CH6 3 m repeat without run 3 (not used)
  current/                  INA219 records, current_v3_summary.csv, energy_table.py -> Table 1
scripts/
  fig01_setup/              make_fig01_setup_v2.py and photos               -> Fig. 1
```

## File naming

| Token | Meaning |
|---|---|
| `b1`, `b2` | board 1, board 2 |
| `ch01`, `ch06`, `ch13` | Wi-Fi channel 1 (2.412 GHz), 6 (2.437 GHz), 13 (2.472 GHz) |
| `p20dBm` ... `p02dBm`, `p00dBm`, `m20dBm` | requested TX power +20 ... +2, 0, -20 dBm (0 and -20 are rejected by the driver and run at the previous +2 dBm) |
| `d0.5m` ... `d3.0m` | TX-RX distance |
| `run1`-`run3`, `asc` / `desc` | repetition and order of the requests within the run |
| `txoff`, `ambient` | TX switched off |
| `backup` | extra recording, not used in the paper |

Examples: `cond_b1_ch06_p20dBm.csv`, `rx1m_b1_ch13_p08dBm.csv`, `ambient_ch06_run2.csv`,
`cs_ch01_d1.5m_run2_asc.csv`, `current_ch06_p04dBm.csv`.

## Reproducing the figures and Table 1

Python 3 with `numpy`, `pandas`, `matplotlib`, `pillow` (and `pyserial` for the loggers).

```
cd data/antenna     && python make_fig02_antenna.py
cd data/spectrum    && python make_fig03_tx_spectrum_v2.py && python make_fig04_rx_spectrum_v2.py
cd data/case_study  && python make_fig05_case_study_v2.py     # also writes case_study_v2_stats.csv
cd data/current     && python energy_table.py                 # needs case_study_v2_stats.csv
cd data/cw_reference && python cw_reference.py
cd scripts/fig01_setup && python make_fig01_setup_v2.py
```

## File formats

- **Spectrum**: Keysight N9322C export; header with the analyzer settings, then `Trace Data`
  with frequency (Hz) and level (dBm per RBW). Channel power = sum over the 22 MHz occupied
  bandwidth of 802.11b (+/-11 MHz) of 10^(P/10) * df / (1.06 * RBW).
- **Case study**: one row per received packet:
  `distance_m, channel, env, note, date_time, run, order, level, req_dBm, raw_applied, seq,
  tx_ts_us, rx_ts_us, inter_us, rssi, noise, rate, sig_len, ch, bb_format, rx_state`.
  Loss = 1 - (distinct `seq` 0-999) / 1000 per request.
  `case_study_v2_summary.csv` is the summary written by the logger during the measurement.
- **Current**: `t_us, raw, current_mA`, one INA219 conversion per 0.53 ms, recorded at 1.85 kS/s, TX supplied at its 5 V pin.
  `current_idle_not_sending.csv` = board powered, ESP-NOW initialized, not sending;
  `current_sensor_offset_unpowered.csv` = TX board unpowered (sensor offset).
  In `current_v3_summary.csv`, rows marked `not_included` are setup records (offset, LED test,
  a record with reversed sense wires) without a TX burst; `energy_table.py` skips them.

## Notes

- `data/cw_reference`: with the generator connected through adapters only, 0 dBm was read as
  -7.4 dBm on the analyzer marker (no file saved); `cw_reference.py` subtracts this common
  offset to give the loss of each path (SMA cable 1.0-1.3 dB, pigtail with two adapters
  2.3-3.1 dB at 0 and -20 dBm).

- R2 connects to the analyzer through the N-to-SMA adapter of the CW reference.
- Absolute conducted levels are uncalibrated (see the paper); only relative levels are interpreted.
- Original file names at measurement time are listed in `data/file_index.csv`.

## License

Code: MIT License (`LICENSE`). Data and photos: CC BY 4.0 (`LICENSE-DATA`).
