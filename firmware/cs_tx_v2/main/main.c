/*
 * cs_tx_v2 — case-study TX (review revision, 2026-12-03)
 * Changes vs Claude outputs/firmware/tx:
 *  - power levels = raw 80,64,48,32,16,8 (+20,+16,+12,+8,+4,+2 dBm), same as spectrum v2
 *  - every level: esp_wifi_set_max_tx_power() return code + readback; the applied raw
 *    value is carried in every packet (mcs_index field)
 *  - start command from RX/PC carries run number and order (0 = high->low, 1 = low->high);
 *    run is carried in scenario_id, level index in payload[0], order in payload[1]
 *  - LED OFF during the sweep, white blinks 2 s when done, channel colour when idle
 */
/*
 * AI RF Control — TX Firmware
 * ESP32-C5 DevKit v2.0 (N16R8)
 * ESP-IDF v6.x
 *
 * Hardware:
 *   BTN1   = GPIO5   short press = cycle channel CH1 → CH6 → CH11
 *   BTN2   = GPIO4   short press = trigger power sweep (500 pkts × 11 levels)
 *   BTN1+2 = both    cancel ongoing sweep / reset readiness
 *   RGB    = GPIO27  WS2812B — color = current channel
 *
 * Sweep timing:
 *   relay before send  = 3 s   (LED blinks immediately)
 *   packets per level  = 500
 *   delay per packet   = 10 ms
 *   pause between lvls = 1 s
 *   total sweep time   ≈ 68 s
 */

#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"
#include "esp_wifi.h"
#include "esp_now.h"
#include "esp_log.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "nvs_flash.h"
#include "driver/gpio.h"
#include "led_strip.h"

static const char *TAG = "TX";

/* ═══════════════════════════════════════════════
 * Pin / Parameter Defines
 * ═══════════════════════════════════════════════ */
#define BTN1_GPIO           4
#define BTN2_GPIO           5
#define RGB_GPIO            27
#define RGB_LED_COUNT       1

#define PKTS_PER_LEVEL      1000
#define PKT_DELAY_MS        10      /* delay between packets */
#define LEVEL_PAUSE_MS      1000    /* pause between power levels */
#define RELAY_MS            3000    /* wait before first packet */
#define LED_BLINK_MS        1000    /* 1s on / 1s off */
#define DEBOUNCE_MS         20

/* ═══════════════════════════════════════════════
 * Channel Config  CH1=Red  CH6=Green  CH13=Blue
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
 * Power Levels  HIGH → LOW
 * ═══════════════════════════════════════════════ */
#define POWER_COUNT  6
static const int8_t power_list[POWER_COUNT] =        /* requested dBm (label) */
    {20, 16, 12, 8, 4, 2};
static const int8_t power_raw[POWER_COUNT]  =        /* value passed to driver */
    {80, 64, 48, 32, 16, 8};

/* ═══════════════════════════════════════════════
 * Packet Struct  (must match RX side)
 * ═══════════════════════════════════════════════ */
#pragma pack(push, 1)
typedef struct {
    uint16_t seq_num;        /* 0–499 / 0xFFFE=START / 0xFFFF=END */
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
 * Button Events
 * ═══════════════════════════════════════════════ */
typedef enum {
    BTN_NONE,
    BTN1_SHORT,   /* cycle channel */
    BTN2_SHORT,   /* start sweep   */
    BTN_CANCEL,   /* both pressed  */
    BTN_REMOTE,   /* ESP-NOW cmd from RX */
} btn_event_t;

/* ═══════════════════════════════════════════════
 * Globals
 * ═══════════════════════════════════════════════ */
static led_strip_handle_t  led;
static QueueHandle_t       btn_queue;
static volatile bool       is_sending   = false;
static volatile bool       cancel_flag  = false;
static volatile uint8_t    run_no       = 0;      /* from start command */
static volatile uint8_t    run_order    = 0;      /* 0 = high->low, 1 = low->high */
static volatile int64_t    done_led_until = 0;

static uint8_t broadcast_mac[6] = {0xFF, 0xFF, 0xFF, 0xFF, 0xFF, 0xFF};

/* ═══════════════════════════════════════════════
 * LED Helpers
 * ═══════════════════════════════════════════════ */
/* ═══ External 4-pin RGB LED (onboard WS2812 is broken) ═══
 *  GPIO --[220R]-- R / G / B leg,  longest leg (common) -- GND  (common cathode)
 *  Set LED_COMMON_ANODE 1 if the common leg goes to 3V3 instead.          */
#define LED_R_GPIO        8
#define LED_G_GPIO        9
#define LED_B_GPIO        10
#define LED_COMMON_ANODE  1

static void ext_led_write(int r_on, int g_on, int b_on)
{
    int on = LED_COMMON_ANODE ? 0 : 1, off = 1 - on;
    gpio_set_level(LED_R_GPIO, r_on ? on : off);
    gpio_set_level(LED_G_GPIO, g_on ? on : off);
    gpio_set_level(LED_B_GPIO, b_on ? on : off);
}

static void ext_led_init(void)
{
    gpio_config_t io = {
        .pin_bit_mask = (1ULL << LED_R_GPIO) | (1ULL << LED_G_GPIO) | (1ULL << LED_B_GPIO),
        .mode = GPIO_MODE_OUTPUT,
        .pull_up_en = GPIO_PULLUP_DISABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    gpio_config(&io);
    /* self-test at boot: R, G, B, white, 0.4 s each */
    ext_led_write(1, 0, 0); vTaskDelay(pdMS_TO_TICKS(400));
    ext_led_write(0, 1, 0); vTaskDelay(pdMS_TO_TICKS(400));
    ext_led_write(0, 0, 1); vTaskDelay(pdMS_TO_TICKS(400));
    ext_led_write(1, 1, 1); vTaskDelay(pdMS_TO_TICKS(400));
    ext_led_write(0, 0, 0);
    printf("LED:SELFTEST done (R=GPIO%d G=GPIO%d B=GPIO%d)\r\n", LED_R_GPIO, LED_G_GPIO, LED_B_GPIO);
}

static void led_set(uint8_t r, uint8_t g, uint8_t b)
{
    ext_led_write(r >= 100, g >= 100, b >= 100);   /* on/off per colour */
}

static void led_show_channel(void)
{
    led_set(ch_rgb[ch_idx][0], ch_rgb[ch_idx][1], ch_rgb[ch_idx][2]);
}

static void led_off(void)
{
    led_set(0, 0, 0);
}

/* ═══════════════════════════════════════════════
 * LED Blink Task  (runs while is_sending == true)
 * ═══════════════════════════════════════════════ */
static void led_blink_task(void *arg)
{
    for (;;) {
        if (is_sending) {                           /* OFF during the sweep */
            led_off();
            vTaskDelay(pdMS_TO_TICKS(100));
        } else if (esp_timer_get_time() < done_led_until) {
            led_set(220, 220, 220);                 /* done: white blinks */
            vTaskDelay(pdMS_TO_TICKS(150));
            led_off();
            vTaskDelay(pdMS_TO_TICKS(150));
        } else {
            led_show_channel();                     /* solid = idle */
            vTaskDelay(pdMS_TO_TICKS(50));
        }
    }
}

/* ═══════════════════════════════════════════════
 * TX Power
 * ═══════════════════════════════════════════════ */
static int8_t set_tx_power_raw(int8_t raw, esp_err_t *err_out)
{
    esp_err_t err = esp_wifi_set_max_tx_power(raw);
    int8_t rb = 0;
    esp_wifi_get_max_tx_power(&rb);
    if (err_out) *err_out = err;
    return rb;                                       /* applied raw value */
}

/* ═══════════════════════════════════════════════
 * Delay helper: interruptible by cancel_flag
 *   breaks into 100ms chunks so cancel responds fast
 * ═══════════════════════════════════════════════ */
static bool delay_cancellable(uint32_t total_ms)
{
    uint32_t chunks = total_ms / 100;
    for (uint32_t i = 0; i < chunks; i++) {
        if (cancel_flag) return false;   /* cancelled */
        vTaskDelay(pdMS_TO_TICKS(100));
    }
    uint32_t rem = total_ms % 100;
    if (rem && !cancel_flag)
        vTaskDelay(pdMS_TO_TICKS(rem));
    return !cancel_flag;
}

/* ═══════════════════════════════════════════════
 * Send Task
 * ═══════════════════════════════════════════════ */
static void send_task(void *arg)
{
    btn_event_t ev;
    for (;;) {
        if (xQueueReceive(btn_queue, &ev, portMAX_DELAY) != pdTRUE) continue;

        switch (ev) {

        /* ── BTN2: Cycle Channel  CH1→CH6→CH13 ── */
        case BTN2_SHORT:
            if (!is_sending) {
                ch_idx = (ch_idx + 1) % CH_COUNT;
                esp_wifi_set_channel(ch_list[ch_idx], WIFI_SECOND_CHAN_NONE);
                /* led_blink_task will pick up new color automatically */
                ESP_LOGI(TAG, "Channel → CH%d", ch_list[ch_idx]);
            }
            break;

        /* ── BTN1 / Remote trigger: Power Sweep ── */
        case BTN_REMOTE:        /* ESP-NOW from RX — identical to local BTN1 */
        case BTN1_SHORT:
            if (is_sending) break;   /* ignore while already sending */

            is_sending  = true;      /* LED starts blinking immediately */
            cancel_flag = false;

            ESP_LOGI(TAG, "SWEEP START  relay %d s ...", RELAY_MS / 1000);

            /* ── Countdown log (for serial monitor; RX side echoes its own) ── */
            {
                int cd = RELAY_MS / 1000;
                for (; cd > 0 && !cancel_flag; cd--) {
                    printf("CNTDOWN:%d\r\n", cd);
                    fflush(stdout);
                    vTaskDelay(pdMS_TO_TICKS(1000));
                }
            }

            /* ── Relay 3 s before first packet ── */
            if (cancel_flag) {
                ESP_LOGI(TAG, "SWEEP CANCELLED during relay");
                is_sending = false;
                break;
            }

            /* ── 11 Power Levels ── */
            uint8_t run = run_no, order = run_order;
            printf("SWEEP:START,run=%u,order=%s\r\n", run, order ? "asc" : "desc");
            for (int k = 0; k < POWER_COUNT && !cancel_flag; k++) {
                int li = order ? (POWER_COUNT - 1 - k) : k;
                int8_t dbm = power_list[li];

                esp_err_t serr;
                int8_t applied = set_tx_power_raw(power_raw[li], &serr);
                printf("LEVEL,run=%u,idx=%d,req=%d,raw=%d,ret=%s,readback=%d\r\n",
                       run, li, dbm, power_raw[li], esp_err_to_name(serr), applied);
                fflush(stdout);
                esp_wifi_set_channel(ch_list[ch_idx], WIFI_SECOND_CHAN_NONE);
                vTaskDelay(pdMS_TO_TICKS(5));   /* radio settle */

                ESP_LOGI(TAG, "Level %2d/%d  %+4d dBm  CH%d",
                         li + 1, POWER_COUNT, dbm, ch_list[ch_idx]);

                /* ── Marker START ── */
                test_packet_t pkt;
                memset(&pkt, 0, sizeof(pkt));
                pkt.tx_power_dbm = dbm;
                pkt.channel      = ch_list[ch_idx];
                pkt.mcs_index    = (uint8_t)applied;   /* applied raw (0.25 dBm) */
                pkt.scenario_id  = run;
                pkt.payload[0]   = (uint8_t)li;
                pkt.payload[1]   = order;
                pkt.seq_num      = SEQ_MARKER_START;
                pkt.timestamp_us = (uint32_t)(esp_timer_get_time() & 0xFFFFFFFF);
                esp_now_send(broadcast_mac, (uint8_t *)&pkt, sizeof(pkt));
                vTaskDelay(pdMS_TO_TICKS(20));

                /* ── 500 Packets ── */
                for (uint16_t p = 0; p < PKTS_PER_LEVEL && !cancel_flag; p++) {
                    pkt.seq_num      = p;
                    pkt.timestamp_us = (uint32_t)(esp_timer_get_time() & 0xFFFFFFFF);
                    esp_now_send(broadcast_mac, (uint8_t *)&pkt, sizeof(pkt));
                    vTaskDelay(pdMS_TO_TICKS(PKT_DELAY_MS));
                }

                /* ── Marker END ── */
                if (!cancel_flag) {
                    pkt.seq_num      = SEQ_MARKER_END;
                    pkt.timestamp_us = (uint32_t)(esp_timer_get_time() & 0xFFFFFFFF);
                    esp_now_send(broadcast_mac, (uint8_t *)&pkt, sizeof(pkt));
                    vTaskDelay(pdMS_TO_TICKS(20));
                }

                /* ── Pause 1 s between levels (skip after last) ── */
                if (k < POWER_COUNT - 1 && !cancel_flag) {
                    if (!delay_cancellable(LEVEL_PAUSE_MS)) break;
                }
            }

            if (cancel_flag) {
                ESP_LOGI(TAG, "SWEEP CANCELLED");
            } else {
                printf("CMD:SWEEP_DONE\r\n");
                fflush(stdout);
                ESP_LOGI(TAG, "SWEEP COMPLETE — all %d levels done", POWER_COUNT);
            }

            is_sending  = false;
            if (!cancel_flag) done_led_until = esp_timer_get_time() + 2000000LL;
            cancel_flag = false;
            break;

        /* ── BTN1+BTN2: Cancel / Reset ── */
        case BTN_CANCEL:
            if (is_sending) {
                cancel_flag = true;
                ESP_LOGI(TAG, "Cancel requested");
            } else {
                /* Not sending → reset readiness */
                cancel_flag = false;
                ESP_LOGI(TAG, "Reset readiness");
            }
            break;

        default: break;
        }
    }
}

/* ═══════════════════════════════════════════════
 * Button Task  (polling + debounce)
 * ═══════════════════════════════════════════════ */
static void button_task(void *arg)
{
    /* Wait for GPIO pull-ups to settle after boot */
    vTaskDelay(pdMS_TO_TICKS(500));

    bool b1_prev   = false, b2_prev = false;
    int  both_count = 0;   /* consecutive 10ms samples where BOTH = LOW */

    for (;;) {
        bool b1 = (gpio_get_level(BTN1_GPIO) == 1);  /* NC: pressed = circuit open = HIGH */
        bool b2 = (gpio_get_level(BTN2_GPIO) == 1);  /* NC: pressed = circuit open = HIGH */

        /* ── Both pressed → accumulate stable samples ── */
        /* Must see BOTH LOW for 30 consecutive polls (300 ms)           */
        /* Any HIGH reading resets the counter — robust against noise    */
        if (b1 && b2) {
            both_count++;
            if (both_count == 30) {   /* 30 × 10ms = 300ms confirmed */
                cancel_flag = true;          /* set directly — works even during sweep */
                btn_event_t ev = BTN_CANCEL;
                xQueueSend(btn_queue, &ev, 0);
                ESP_LOGI(TAG, "BTN1+BTN2 held — CANCEL");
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

        /* Either pin is HIGH → reset both counter */
        both_count = 0;

        /* ── BTN1 release → channel cycle ── */
        if (!b1 && b1_prev) {
            btn_event_t ev = BTN1_SHORT;
            xQueueSend(btn_queue, &ev, 0);
        }

        /* ── BTN2 release → start sweep ── */
        if (!b2 && b2_prev) {
            btn_event_t ev = BTN2_SHORT;
            xQueueSend(btn_queue, &ev, 0);
        }

        b1_prev = b1;
        b2_prev = b2;
        vTaskDelay(pdMS_TO_TICKS(10));
    }
}

/* ═══════════════════════════════════════════════
 * Remote Command Protocol  (1-byte from RX)
 * ═══════════════════════════════════════════════ */
#define CMD_START_SWEEP  0xA5   /* sent by RX GPIO4 button or PC "Start TX" button */

/* ═══════════════════════════════════════════════
 * ESP-NOW Receive Callback  (command from RX)
 * ═══════════════════════════════════════════════ */
static void espnow_recv_cb(const esp_now_recv_info_t *recv_info,
                            const uint8_t *data, int len)
{
    (void)recv_info;
    /* 1-byte command packet — different size from test_packet_t (62 bytes),
     * so we can distinguish without an explicit packet-type field. */
    if (len >= 1 && len <= 4 && data[0] == CMD_START_SWEEP) {
        if (len >= 3) { run_no = data[1]; run_order = data[2] ? 1 : 0; }
        btn_event_t ev = BTN_REMOTE;
        xQueueSend(btn_queue, &ev, 0);
        ESP_LOGI(TAG, "CMD:REMOTE_TRIGGER received");
    }
}

/* ═══════════════════════════════════════════════
 * ESP-NOW Send Callback
 * ═══════════════════════════════════════════════ */
static void espnow_send_cb(const esp_now_send_info_t *tx_info,
                            esp_now_send_status_t status)
{
    (void)tx_info;
    (void)status;
}

/* ═══════════════════════════════════════════════
 * WiFi + ESP-NOW Init
 * ═══════════════════════════════════════════════ */
static void wifi_espnow_init(void)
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

    ESP_ERROR_CHECK(esp_now_init());
    esp_now_register_send_cb(espnow_send_cb);
    esp_now_register_recv_cb(espnow_recv_cb);   /* receive start-cmd from RX */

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

    /* LED strip */
    led_strip_config_t strip_cfg = {
        .strip_gpio_num         = RGB_GPIO,
        .max_leds               = RGB_LED_COUNT,
        .led_model              = LED_MODEL_WS2812,
        .color_component_format = LED_STRIP_COLOR_COMPONENT_FMT_GRB,
        .flags.invert_out       = false,
    };
    led_strip_rmt_config_t rmt_cfg = {
        .resolution_hz = 10 * 1000 * 1000,
        .flags.with_dma = false,
    };
    ESP_ERROR_CHECK(led_strip_new_rmt_device(&strip_cfg, &rmt_cfg, &led));
    ext_led_init();                 /* external RGB LED */

    /* Buttons — input with pull-up */
    gpio_config_t btn_cfg = {
        .pin_bit_mask = (1ULL << BTN1_GPIO) | (1ULL << BTN2_GPIO),
        .mode         = GPIO_MODE_INPUT,
        .pull_up_en   = GPIO_PULLUP_ENABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type    = GPIO_INTR_DISABLE,
    };
    gpio_config(&btn_cfg);

    /* WiFi + ESP-NOW */
    wifi_espnow_init();

    /* Start tasks */
    btn_queue = xQueueCreate(8, sizeof(btn_event_t));
    xTaskCreate(button_task,    "btn",      4096, NULL, 10, NULL);
    xTaskCreate(send_task,      "send",     8192, NULL,  5, NULL);
    xTaskCreate(led_blink_task, "led_blink",2048, NULL,  3, NULL);

    ESP_LOGI(TAG, "TX ready | CH%d | BTN1=sweep  BTN2=channel(CH1→CH6→CH13)  BTN1+2=cancel",
             ch_list[ch_idx]);
}
