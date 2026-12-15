/*
 * cs_rx_v2 — case-study RX logger (review revision, 2026-12-03)
 * Changes vs Claude outputs/firmware/rx:
 *  - CSI disabled; one compact line per packet:
 *      PKT:run,order,level,req_dBm,raw_applied,seq,tx_ts_us,rx_ts_us,inter_us,
 *          rssi,noise,rate,sig_len,ch,bb_format,rx_state
 *  - start command carries run number and order:
 *      PC serial  "CMD:START,<run>,<order>"   (order 0 = high->low, 1 = low->high)
 *      BTN1       run = previous+1, order alternates (odd runs high->low)
 *  - LED OFF while packets arrive
 */
/*
 * AI RF Control — RX Firmware
 * ESP32-C5 DevKit v2.0 (N16R8)
 * ESP-IDF v6.x
 *
 * Hardware:
 *   BTN1   = GPIO5   cycle channel CH1 → CH6 → CH11 (sync กับ TX)
 *   BTN2   = GPIO4   send ESP-NOW start command → TX begins 3 s countdown + sweep
 *   RGB    = GPIO27  WS2812B — color = current channel
 *   USB    = 921600 baud → PC Logger  (USB-JTAG / COM port)
 *
 * Serial Output Format:
 *   MARKER:START,power=X,channel=Y
 *   CSV_DATA:seq,ts_us,tx_pwr,ch,mcs,rssi,noise,amp0..63,ph0..63
 *   MARKER:END,power=X,received=N
 *
 * Fix notes (IDF v6.1):
 *   - DO NOT call uart_driver_install(UART_NUM_0,...) — IDF console already
 *     owns UART0.  Doing so causes CPU_LOCKUP at boot.
 *   - Instead: reconfigure baud via uart_param_config() only, then write
 *     data with printf / fwrite through the VFS (stdout).
 *   - sdkconfig.defaults sets CONFIG_ESPTOOLPY_FLASHSIZE="16MB" for N16R8.
 */

#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <math.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"
#include "freertos/semphr.h"
#include "esp_wifi.h"
#include "esp_now.h"
#include "esp_log.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "nvs_flash.h"
#include "driver/gpio.h"
#include "driver/uart.h"
#include "led_strip.h"

static const char *TAG = "RX";

/* ═══════════════════════════════════════════════
 * Pin / Parameter Defines
 * ═══════════════════════════════════════════════ */
#define BTN1_GPIO        4    /* send ESP-NOW start command to TX */
#define BTN2_GPIO        5    /* cycle channel */
#define RGB_GPIO         27
#define RGB_LED_COUNT    1

/* UART0 is IDF console — we only change its baud rate, never re-install driver */
#define UART_PORT        UART_NUM_0
#define UART_BAUD        921600

#define TIMEOUT_NO_END_S 60    /* alert if no MARKER:END in 60s */
#define DEBOUNCE_MS      20

/* Remote trigger command byte — must match TX CMD_START_SWEEP */
#define CMD_START_SWEEP  0xA5

/* ─── helper: write a string through stdout (IDF VFS → UART0) ─── */
static inline void uart_out(const char *buf, int len)
{
    fwrite(buf, 1, (size_t)len, stdout);
    fflush(stdout);
}

/* ═══════════════════════════════════════════════
 * Channel Config
 * ═══════════════════════════════════════════════ */
#define CH_COUNT   3
static const uint8_t ch_list[CH_COUNT]   = {1, 6, 13};
static const uint8_t ch_rgb[CH_COUNT][3] = {
    {255,   0,   0},   /* CH1  = Red   */
    {  0, 255,   0},   /* CH6  = Green */
    {  0,   0, 255},   /* CH13 = Blue  */
};
static uint8_t ch_idx = 1;   /* default = CH6 (index 1) */

/* ═══════════════════════════════════════════════
 * Packet Struct  (must match TX side)
 * ═══════════════════════════════════════════════ */
#pragma pack(push, 1)
typedef struct {
    uint16_t seq_num;
    uint32_t timestamp_us;
    int8_t   tx_power_dbm;
    uint8_t  channel;
    uint8_t  mcs_index;
    uint8_t  scenario_id;
    float    distance_m;
    uint8_t  payload[48];
} test_packet_t;
#pragma pack(pop)

#define SEQ_MARKER_START  0xFFFE
#define SEQ_MARKER_END    0xFFFF

/* ═══════════════════════════════════════════════
 * CSI Buffer  (shared between CSI cb and output task)
 * ═══════════════════════════════════════════════ */
#define CSI_BUF_LEN  128
typedef struct {
    int8_t  buf[CSI_BUF_LEN];
    uint8_t len;
    int8_t  rssi;
    int8_t  noise_floor;
    uint8_t rate;
    bool    valid;
} csi_snapshot_t;

static csi_snapshot_t    csi_snap;
static SemaphoreHandle_t csi_mutex;

/* ═══════════════════════════════════════════════
 * Output Queue  (from ESP-NOW cb → output task)
 * All rx_ctrl fields captured per packet.
 * ═══════════════════════════════════════════════ */
typedef struct {
    test_packet_t pkt;
    /* ── from esp_wifi_rxctrl_t (ESP32-C5 / WiFi 6) ── */
    int8_t   rssi;              /* signal strength (dBm) */
    int8_t   noise_floor;       /* noise floor (dBm) */
    uint8_t  rate;              /* PHY rate (L-SIG Rate field) */
    uint8_t  rxmatch0;          /* frame matched interface 0 */
    uint8_t  rxmatch1;          /* frame matched interface 1 */
    uint8_t  rxmatch2;          /* frame matched interface 2 */
    uint8_t  rxmatch3;          /* frame matched interface 3 */
    uint32_t he_siga1;          /* HE-SIG-A1 / HT-SIG / VHT-SIG */
    uint8_t  rxend_state;       /* hw reception state (0=OK) */
    uint16_t he_siga2;          /* HE-SIG-A2 */
    uint8_t  is_group;          /* 1 = group-addressed frame */
    uint32_t wifi_ts;           /* WiFi layer timestamp (µs) */
    uint8_t  channel;           /* primary channel */
    uint8_t  second;            /* secondary channel (HT40) */
    uint16_t rx_ch_est_len;     /* channel estimate length */
    uint8_t  rx_ch_est_vld;     /* channel estimate valid flag */
    uint8_t  cur_bb_format;     /* wifi_rx_bb_format_t: 0=11b 1=11g 2=HT 3=VHT 4=HE_SU … */
    uint16_t sigb_len;          /* SIG-B length (MAC v3: 10-bit field) */
    uint16_t sig_len;           /* MPDU length incl FCS (bytes) */
    uint16_t dump_len;          /* MPDU length excl FCS (bytes) */
    uint8_t  rx_state;          /* 0=OK else error */
    /* ── computed at receive time ── */
    int64_t  rx_time_us;        /* esp_timer_get_time() at receive */
} output_item_t;

#define QUEUE_LEN  64
static QueueHandle_t output_queue;

/* ═══════════════════════════════════════════════
 * Globals
 * ═══════════════════════════════════════════════ */
static uint8_t broadcast_mac[6] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};

static led_strip_handle_t led;
static volatile uint32_t  pkt_count     = 0;
static volatile bool      seg_active    = false;
static volatile int8_t    seg_power     = 0;
static volatile uint32_t  last_pkt_time = 0;

/* ═══════════════════════════════════════════════
 * LED Helpers
 * ═══════════════════════════════════════════════ */
static void led_set(uint8_t r, uint8_t g, uint8_t b)
{
    led_strip_set_pixel(led, 0, r, g, b);
    led_strip_refresh(led);
}

static void led_show_channel(void)
{
    led_set(ch_rgb[ch_idx][0], ch_rgb[ch_idx][1], ch_rgb[ch_idx][2]);
}

static void led_blink_receive(void)
{
    led_set(0, 0, 0);          /* LED OFF while packets arrive */
}

/* ═══════════════════════════════════════════════
 * UART Baud-Rate Init
 *
 * IDF already installed a console driver on UART0.
 * We MUST NOT call uart_driver_install() again —
 * doing so triggers an assert → CPU_LOCKUP.
 * Solution: only change the baud rate register,
 * then use stdout (VFS) for all data writes.
 * ═══════════════════════════════════════════════ */
static void uart_baud_init(void)
{
    uart_config_t cfg = {
        .baud_rate  = UART_BAUD,          /* 921600 */
        .data_bits  = UART_DATA_8_BITS,
        .parity     = UART_PARITY_DISABLE,
        .stop_bits  = UART_STOP_BITS_1,
        .flow_ctrl  = UART_HW_FLOWCTRL_DISABLE,
        .source_clk = UART_SCLK_DEFAULT,
    };
    /* uart_param_config is safe to call even when VFS owns the port —
     * it only touches hardware registers, no driver state. */
    uart_param_config(UART_PORT, &cfg);

    /* stdout is line-buffered by default; make it unbuffered so every
     * fwrite/fflush goes out immediately without waiting for '\n'. */
    setvbuf(stdout, NULL, _IONBF, 0);
}

/* ═══════════════════════════════════════════════
 * CSI Callback  (WiFi driver context)
 * ═══════════════════════════════════════════════ */
__attribute__((unused)) static void wifi_csi_cb(void *ctx, wifi_csi_info_t *info)
{
    if (!info || !info->buf) return;

    if (xSemaphoreTake(csi_mutex, 0) == pdTRUE) {   /* non-blocking */
        uint8_t copy_len = info->len < CSI_BUF_LEN
                           ? info->len : CSI_BUF_LEN;
        memcpy(csi_snap.buf, info->buf, copy_len);
        csi_snap.len         = copy_len;
        csi_snap.rssi        = info->rx_ctrl.rssi;
        csi_snap.noise_floor = info->rx_ctrl.noise_floor;
        csi_snap.rate        = info->rx_ctrl.rate;
        csi_snap.valid       = true;
        xSemaphoreGive(csi_mutex);
    }
}

/* ═══════════════════════════════════════════════
 * ESP-NOW Receive Callback
 * ═══════════════════════════════════════════════ */
static void espnow_recv_cb(const esp_now_recv_info_t *recv_info,
                            const uint8_t *data, int len)
{
    if (len != sizeof(test_packet_t)) return;

    output_item_t item;
    memcpy(&item.pkt, data, sizeof(test_packet_t));

    /* Copy every available rx_ctrl field (ESP32-C5 / esp_wifi_rxctrl_t) */
    const wifi_pkt_rx_ctrl_t *rc = recv_info->rx_ctrl;
    item.rssi           = rc->rssi;
    item.noise_floor    = rc->noise_floor;
    item.rate           = rc->rate;
    item.rxmatch0       = rc->rxmatch0;
    item.rxmatch1       = rc->rxmatch1;
    item.rxmatch2       = rc->rxmatch2;
    item.rxmatch3       = rc->rxmatch3;
    item.he_siga1       = rc->he_siga1;
    item.rxend_state    = rc->rxend_state;
    item.he_siga2       = rc->he_siga2;
    item.is_group       = rc->is_group;
    item.wifi_ts        = rc->timestamp;
    item.channel        = rc->channel;
    item.second         = rc->second;
    item.rx_ch_est_len  = rc->rx_channel_estimate_len;
    item.rx_ch_est_vld  = rc->rx_channel_estimate_info_vld;
    item.cur_bb_format  = rc->cur_bb_format;
    item.sigb_len       = rc->sigb_len;
    item.sig_len        = rc->sig_len;
    item.dump_len       = rc->dump_len;
    item.rx_state       = rc->rx_state;

    /* RX wall-clock time */
    item.rx_time_us  = esp_timer_get_time();

    /* Send to output queue (non-blocking: drop if full) */
    xQueueSend(output_queue, &item, 0);
}

/* ═══════════════════════════════════════════════
 * Output Task  (formats & writes Serial)
 * ═══════════════════════════════════════════════ */
static void output_task(void *arg)
{
    static char  line[768];       /* 32 columns × ~12 chars each */
    output_item_t item;
    int64_t prev_rx_time_us = 0;  /* for inter-packet delay */

    /* ── Print CSV header once at startup ── */
    static const char hdr[] =
        "#PKT:run,order,level,req_dBm,raw_applied,seq,tx_ts_us,rx_ts_us,inter_us,"
        "rssi,noise,rate,sig_len,ch,bb_format,rx_state\r\n";
    uart_out(hdr, sizeof(hdr) - 1);

    for (;;) {
        if (xQueueReceive(output_queue, &item, pdMS_TO_TICKS(100)) != pdTRUE) {
            /* Timeout check */
            if (seg_active) {
                uint32_t now = (uint32_t)(esp_timer_get_time() / 1000000);
                if (now - last_pkt_time > TIMEOUT_NO_END_S) {
                    static const char tmout[] = "TIMEOUT:no MARKER_END\r\n";
                    uart_out(tmout, sizeof(tmout) - 1);
                    seg_active = false;
                }
            }
            continue;
        }

        test_packet_t *pkt = &item.pkt;

        /* ── MARKER: START ── */
        if (pkt->seq_num == SEQ_MARKER_START) {
            pkt_count     = 0;
            seg_active    = true;
            seg_power     = pkt->tx_power_dbm;
            prev_rx_time_us = 0;
            last_pkt_time = (uint32_t)(esp_timer_get_time() / 1000000);
            int n = snprintf(line, sizeof(line),
                             "MARKER:START,power=%d,channel=%u\r\n",
                             pkt->tx_power_dbm, pkt->channel);
            uart_out(line, n);
            led_blink_receive();
            continue;
        }

        /* ── MARKER: END ── */
        if (pkt->seq_num == SEQ_MARKER_END) {
            seg_active = false;
            int n = snprintf(line, sizeof(line),
                             "MARKER:END,power=%d,received=%lu\r\n",
                             pkt->tx_power_dbm, (unsigned long)pkt_count);
            uart_out(line, n);
            led_show_channel();
            continue;
        }

        /* ── Normal Packet ── */

        /* Auto-recover: start segment if MARKER:START packet was dropped */
        if (!seg_active) {
            pkt_count       = 0;
            seg_active      = true;
            seg_power       = pkt->tx_power_dbm;
            prev_rx_time_us = 0;
            last_pkt_time   = (uint32_t)(esp_timer_get_time() / 1000000);
            int na = snprintf(line, sizeof(line),
                              "MARKER:START,power=%d,channel=%u\r\n",
                              pkt->tx_power_dbm, pkt->channel);
            uart_out(line, na);
        }
        /* Auto-detect power level change — handles lost MARKER packets.
         * If tx_power_dbm changes between consecutive packets, the
         * MARKER:START / MARKER:END for that level was dropped wirelessly.
         * Generate them here from the data stream itself. */
        else if (pkt->tx_power_dbm != seg_power) {
            /* End previous level */
            int nb = snprintf(line, sizeof(line),
                              "MARKER:END,power=%d,received=%lu\r\n",
                              seg_power, (unsigned long)pkt_count);
            uart_out(line, nb);
            /* Start new level */
            pkt_count       = 0;
            seg_power       = pkt->tx_power_dbm;
            prev_rx_time_us = 0;
            last_pkt_time   = (uint32_t)(esp_timer_get_time() / 1000000);
            nb = snprintf(line, sizeof(line),
                          "MARKER:START,power=%d,channel=%u\r\n",
                          pkt->tx_power_dbm, pkt->channel);
            uart_out(line, nb);
        }

        pkt_count++;
        last_pkt_time = (uint32_t)(esp_timer_get_time() / 1000000);

        int64_t inter_us = (prev_rx_time_us > 0)
                           ? (item.rx_time_us - prev_rx_time_us) : 0;
        prev_rx_time_us  = item.rx_time_us;

        int pos = snprintf(line, sizeof(line),
            "PKT:%u,%u,%u,%d,%u,%u,%lu,%lld,%lld,%d,%d,%u,%u,%u,%u,%u\r\n",
            pkt->scenario_id, pkt->payload[1], pkt->payload[0],
            pkt->tx_power_dbm, pkt->mcs_index, pkt->seq_num,
            (unsigned long)pkt->timestamp_us,
            (long long)item.rx_time_us, (long long)inter_us,
            item.rssi, item.noise_floor, item.rate, item.sig_len,
            item.channel, item.cur_bb_format, item.rx_state);

        uart_out(line, pos);

        /* Blink LED every 10 packets */
        if (pkt_count % 10 == 0) led_blink_receive();
    }
}

/* ═══════════════════════════════════════════════
 * Send Start Command to TX via ESP-NOW broadcast
 * ═══════════════════════════════════════════════ */
static uint8_t next_run = 1;

static void send_start_cmd_ro(uint8_t run, uint8_t order)
{
    uint8_t cmd[3] = {CMD_START_SWEEP, run, order};
    esp_now_send(broadcast_mac, cmd, sizeof(cmd));
    char msg[64];
    int n = snprintf(msg, sizeof(msg), "CMD:START_SENT,run=%u,order=%s\r\n",
                     run, order ? "asc" : "desc");
    uart_out(msg, n);
    next_run = run + 1;
}

static void send_start_cmd(void)                 /* button: auto run/order */
{
    uint8_t run = next_run;
    send_start_cmd_ro(run, (run % 2 == 0) ? 1 : 0);   /* odd: desc, even: asc */
}

/* ═══════════════════════════════════════════════
 * Button Task  (BTN1=cycle channel, BTN2=send start cmd)
 * ═══════════════════════════════════════════════ */
static void button_task(void *arg)
{
    bool b1_prev   = false, b2_prev = false;
    int  both_count = 0;   /* consecutive 10ms samples where BOTH pressed */

    for (;;) {
        bool b1 = (gpio_get_level(BTN1_GPIO) == 1);  /* NC: pressed = circuit open = HIGH */
        bool b2 = (gpio_get_level(BTN2_GPIO) == 1);

        /* ── Both pressed → 300ms hold → cancel / reset to ready ── */
        if (b1 && b2) {
            both_count++;
            if (both_count == 30) {   /* 30 × 10ms = 300ms confirmed */
                seg_active = false;
                pkt_count  = 0;
                static const char cancel_msg[] = "RX:CANCELLED\r\n";
                uart_out(cancel_msg, sizeof(cancel_msg) - 1);
                ESP_LOGI(TAG, "BTN1+BTN2 — RX reset to ready");
                /* wait until both released */
                while (gpio_get_level(BTN1_GPIO) == 0 ||
                       gpio_get_level(BTN2_GPIO) == 0) {
                    vTaskDelay(pdMS_TO_TICKS(10));
                }
                b1_prev = b2_prev = false;
                both_count = 0;
            }
            vTaskDelay(pdMS_TO_TICKS(10));
            continue;
        }
        both_count = 0;

        /* ── BTN1: send start command to TX → enter RX mode ── */
        if (!b1 && b1_prev) {
            send_start_cmd();
            static const char rx_mode_msg[] = "SWITCHING TO RX MODE...\r\n";
            uart_out(rx_mode_msg, sizeof(rx_mode_msg) - 1);
            ESP_LOGI(TAG, "BTN1 — start cmd sent, entering RX mode");
        }

        /* ── BTN2: cycle channel  CH1→CH6→CH13 ── */
        if (!b2 && b2_prev) {
            ch_idx = (ch_idx + 1) % CH_COUNT;
            esp_wifi_set_channel(ch_list[ch_idx], WIFI_SECOND_CHAN_NONE);
            led_show_channel();
            ESP_LOGI(TAG, "Channel → CH%d", ch_list[ch_idx]);
            {
                char m[32];
                int n = snprintf(m, sizeof(m), "RX:CH=%u\r\n", ch_list[ch_idx]);
                uart_out(m, n);
            }
        }

        b1_prev = b1;
        b2_prev = b2;
        vTaskDelay(pdMS_TO_TICKS(10));
    }
}

/* ═══════════════════════════════════════════════
 * Serial Command Task
 * Reads lines from stdin (UART0 via VFS).
 * "CMD:START\n" → send ESP-NOW start command to TX.
 * Uses fgets() — safe because IDF VFS owns stdin;
 * we must NOT call uart_driver_install on UART_NUM_0.
 * ═══════════════════════════════════════════════ */
static void serial_cmd_task(void *arg)
{
    char buf[48];
    for (;;) {
        /* fgets blocks until '\n' or EOF (never EOF on UART) */
        if (fgets(buf, sizeof(buf), stdin) != NULL) {
            /* Strip trailing \r\n */
            size_t len = strlen(buf);
            while (len > 0 && (buf[len - 1] == '\n' || buf[len - 1] == '\r')) {
                buf[--len] = '\0';
            }
            unsigned r = 0, o = 0;
            if (sscanf(buf, "CMD:START,%u,%u", &r, &o) == 2) {
                send_start_cmd_ro((uint8_t)r, (uint8_t)(o ? 1 : 0));
            } else if (strcmp(buf, "CMD:START") == 0) {
                send_start_cmd();
            } else if (strcmp(buf, "CMD:CH") == 0) {
                char m[32];
                int n = snprintf(m, sizeof(m), "RX:CH=%u\r\n", ch_list[ch_idx]);
                uart_out(m, n);
            }
        }
        vTaskDelay(pdMS_TO_TICKS(10));  /* yield even if fgets returns quickly */
    }
}

/* ═══════════════════════════════════════════════
 * WiFi + ESP-NOW + CSI Init
 * ═══════════════════════════════════════════════ */
static void wifi_espnow_csi_init(void)
{
    esp_netif_init();
    esp_event_loop_create_default();
    esp_netif_create_default_wifi_sta();

    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&cfg));
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_start());
    ESP_ERROR_CHECK(esp_wifi_set_channel(ch_list[ch_idx],
                                          WIFI_SECOND_CHAN_NONE));

    /* CSI — must configure BEFORE esp_now_init()
     * ESP32-C5 is a pure WiFi 6 (802.11ax) chip.
     * HE SU requires a known peer → fails in broadcast ESP-NOW.
     * Try HT20 mode instead — works without association. */
    /* CSI disabled in v2 (not needed; keeps the serial link light) */

    /* ESP-NOW — init AFTER CSI */
    ESP_ERROR_CHECK(esp_now_init());
    esp_now_register_recv_cb(espnow_recv_cb);

    /* Add broadcast peer so RX can SEND the start command to TX */
    esp_now_peer_info_t peer = {
        .channel = 0,
        .encrypt = false,
        .ifidx   = WIFI_IF_STA,
    };
    memcpy(peer.peer_addr, broadcast_mac, 6);
    ESP_ERROR_CHECK(esp_now_add_peer(&peer));
}

/* ═══════════════════════════════════════════════
 * App Main
 * ═══════════════════════════════════════════════ */
void app_main(void)
{
    ESP_ERROR_CHECK(nvs_flash_init());

    /* Change UART0 baud to 921600 (console keeps its VFS driver).
     * Must NOT call uart_driver_install on UART_NUM_0 — IDF already did. */
    uart_baud_init();

    /* LED strip */
    led_strip_config_t strip_cfg = {
        .strip_gpio_num         = RGB_GPIO,
        .max_leds               = RGB_LED_COUNT,
        .led_model              = LED_MODEL_WS2812,
        .color_component_format = LED_STRIP_COLOR_COMPONENT_FMT_GRB,
        .flags.invert_out       = false,
    };
    led_strip_rmt_config_t rmt_cfg = {
        .resolution_hz  = 10 * 1000 * 1000,
        .flags.with_dma = false,
    };
    ESP_ERROR_CHECK(led_strip_new_rmt_device(&strip_cfg, &rmt_cfg, &led));

    /* Buttons — BTN1 (GPIO4) + BTN2 (GPIO5), input with pull-up */
    gpio_config_t btn_cfg = {
        .pin_bit_mask = (1ULL << BTN1_GPIO) | (1ULL << BTN2_GPIO),
        .mode         = GPIO_MODE_INPUT,
        .pull_up_en   = GPIO_PULLUP_ENABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type    = GPIO_INTR_DISABLE,
    };
    gpio_config(&btn_cfg);

    /* Mutex + Queue */
    csi_mutex    = xSemaphoreCreateMutex();
    output_queue = xQueueCreate(QUEUE_LEN, sizeof(output_item_t));

    /* WiFi + ESP-NOW + CSI */
    wifi_espnow_csi_init();

    /* Show default channel (CH6 = green) */
    led_show_channel();

    static const char ready_msg[] = "RX:READY\r\n";
    uart_out(ready_msg, sizeof(ready_msg) - 1);
    ESP_LOGI(TAG, "RX ready | CH%d | BTN1=start-cmd  BTN2=channel(CH1→CH6→CH13)  BTN1+2=cancel | CSI ON", ch_list[ch_idx]);

    /* Tasks */
    xTaskCreate(output_task,     "output",   8192, NULL, 8, NULL);
    xTaskCreate(button_task,     "btn",      4096, NULL, 5, NULL);
    xTaskCreate(serial_cmd_task, "ser_cmd",  2048, NULL, 4, NULL);
}
