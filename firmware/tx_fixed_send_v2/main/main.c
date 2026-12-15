/*
 * tx_fixed_send_v2  (review revision, 2026-12-03)
 *  - TX power: the same raw values as the case study / current measurements
 *    (80, 64, 48, 32, 16, 8) + two out-of-range requests (0 and -20 dBm, rejected
 *    by the driver -> previous setting stays, see tx_power_readback)
 *  - every esp_wifi_set_max_tx_power() call: return code + readback printed on UART
 *  - LED shows the selected power for 5 s after BTN2 (and the channel for 5 s
 *    after BTN1+2), then turns OFF. It stays OFF while sending, so it does not
 *    disturb the spectrum or the supply-current measurement.
 *    Power code: colour = group, number of blinks = position (see table below)
 *  - send duration 60 s, packet interval unchanged
 *  - end of a send: LED blinks WHITE for 2 s, then OFF
 *  BTN2 order: +20, +16, +12, +8, +4, +2, 0 (out of range), -20 (out of range)
 */
#define POWER_DISPLAY_US (5000000LL)   /* show power code for 5 s after a change */
/*
 * TX Fixed-Power Time Send  —  ESP32-C5 DevKit v2.0 (N16R8)
 * ESP-IDF v5.3+
 *
 * Hardware:
 *   BTN1   = GPIO4   short press  → ส่ง packet 50 วิ ที่ power ปัจจุบัน
 *   BTN2   = GPIO5   short press  → เปลี่ยน TX power +20→+16→...→-20→(+20)
 *   BTN1+2 = both    press+release → เปลี่ยน Channel  CH1→CH6→CH13→(CH1)
 *   RGB    = GPIO27  WS2812B
 *
 * LED Display:
 *   ⚪ White  15ms blink  = กำลังส่ง 50 วิ
 *   🟢 Green  N pulses    = +20(1) / +16(2) / +12(3)
 *   🟡 Yellow N pulses    = +8(1)  /  +4(2) /   0(3)
 *   🟠 Orange N pulses    = -4(1)  /  -8(2) / -12(3)
 *   🔴 Red    N pulses    = -16(1) / -20(2)
 *   🔵 Cyan   N pulses    = CH1(1) / CH6(2) / CH13(3)  แสดง 10 วิ แล้วกลับ
 *
 *   Pulse timing: 100ms on / 100ms off × N  →  700ms pause  →  repeat
 *
 * UART: 921600 baud, TX:START / PKT:... / TX:END / TX:POWER / CH:CHANGED
 */

#include <stdio.h>
#include <string.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/queue.h"
#include "esp_wifi.h"
#include "esp_now.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "esp_event.h"
#include "esp_netif.h"
#include "nvs_flash.h"
#include "driver/gpio.h"
#include "driver/uart.h"
#include "led_strip.h"

static const char *TAG = "TX_FS";

/* ═══════════════════════════════════════════════════════
 *  Pin / Parameter Defines
 * ═══════════════════════════════════════════════════════ */
#define BTN1_GPIO        4          /* ส่ง 50 วิ                   */
#define BTN2_GPIO        5          /* เปลี่ยน power               */
#define RGB_GPIO         27         /* WS2812B                     */
#define RGB_LED_COUNT    1

#define UART_PORT        UART_NUM_0
#define UART_BAUD        921600

#define SEND_DURATION_US (60000000LL)   /* 60 seconds in µs        */
#define PKT_INTERVAL_MS  10             /* ≈100 pkt/s              */

#define CH_DISPLAY_US    (5000000LL)   /* แสดง Cyan 5 วิ         */

/* ═══════════════════════════════════════════════════════
 *  TX Power Levels  (+20 → -20 dBm, step 4)  11 ระดับ
 * ═══════════════════════════════════════════════════════ */
#define POWER_COUNT      8
static const int8_t power_dbm[POWER_COUNT] = {     /* requested level (label) */
    20, 16, 12, 8, 4, 2, 0, -20
};
static const int8_t power_raw[POWER_COUNT] = {     /* value passed to the driver */
    80, 64, 48, 32, 16, 8, 0, -80
};

/* ═══════════════════════════════════════════════════════
 *  Channel List  (3 ระดับ: CH1 / CH6 / CH13)
 * ═══════════════════════════════════════════════════════ */
#define CHANNEL_COUNT    3
static const uint8_t channel_list[CHANNEL_COUNT] = {1, 6, 13};
/* ch_pulse: pulse count สำหรับ Cyan LED  CH1=1 / CH6=2 / CH13=3 */
static const int ch_pulse[CHANNEL_COUNT] = {1, 2, 3};

/* ═══════════════════════════════════════════════════════
 *  LED power code  (colour = group, blinks = position)
 *
 *  GREEN  1/2/3 blinks : +20 / +16 / +12 dBm
 *  YELLOW 1/2/3 blinks :  +8 /  +4 /  +2 dBm
 *  RED    1/2   blinks :   0 / -20 dBm  (out of range: driver keeps previous)
 * ═══════════════════════════════════════════════════════ */
typedef struct { uint8_t r, g, b; } rgb_t;
static const rgb_t zone_color[5] = {
    {  0, 220,   0},   /* Green  */
    {200, 200,   0},   /* Yellow */
    {220,   0,   0},   /* Red    */
    {220,   0,   0},   /* (unused) */
    {220,   0,   0},   /* (unused) */
};

static inline int led_zone(int idx)        { return idx / 3; }          /* 0..4 */
static inline int led_pulse_count(int idx) { return (idx % 3) + 1; }

/* ═══════════════════════════════════════════════════════
 *  Packet Struct  (62 bytes, same as sweep fw — matches RX)
 * ═══════════════════════════════════════════════════════ */
#pragma pack(push, 1)
typedef struct {
    uint16_t seq_num;        /* 0–N data  |  0xFFFF = END marker */
    uint32_t timestamp_us;
    int8_t   tx_power_dbm;
    uint8_t  channel;
    uint8_t  mcs_index;
    uint8_t  scenario_id;
    float    distance_m;
    uint8_t  payload[48];
} test_packet_t;
#pragma pack(pop)

#define SEQ_END  0xFFFF

/* ═══════════════════════════════════════════════════════
 *  Button Events
 * ═══════════════════════════════════════════════════════ */
typedef enum { BTN1_SHORT, BTN2_SHORT, BTN_BOTH } btn_event_t;

/* ═══════════════════════════════════════════════════════
 *  Globals
 * ═══════════════════════════════════════════════════════ */
static led_strip_handle_t  led;
static QueueHandle_t       btn_queue;
static volatile bool       is_sending       = false;
static volatile int        power_idx        = 0;    /* start at +20 dBm */
static volatile int        ch_idx           = 1;    /* start at CH6     */
static volatile bool       ch_display_active = false;
static volatile int64_t    ch_display_end_us = 0;
static volatile int64_t    pw_display_end_us = POWER_DISPLAY_US;  /* show at boot */
static volatile int64_t    done_display_end_us = 0;               /* white blinks after a send */
static uint8_t broadcast_mac[6] = {0xFF,0xFF,0xFF,0xFF,0xFF,0xFF};

/* ═══════════════════════════════════════════════════════
 *  UART Helper
 * ═══════════════════════════════════════════════════════ */
static void uart_out(const char *s)
{
    uart_write_bytes(UART_PORT, s, strlen(s));
}

/* request TX power, print return code and readback */
static void set_power_report(int idx, const char *tag)
{
    char b[160];
    int8_t raw = power_raw[idx];
    esp_err_t err = esp_wifi_set_max_tx_power(raw);
    int8_t rb = 0;
    esp_wifi_get_max_tx_power(&rb);
    snprintf(b, sizeof(b), "%s req=%+ddBm raw=%d ret=%s readback=%d (%.2f dBm)\r\n",
             tag, power_dbm[idx], raw, esp_err_to_name(err), rb, rb * 0.25f);
    uart_out(b);
}

/* ═══════════════════════════════════════════════════════
 *  LED Helpers
 * ═══════════════════════════════════════════════════════ */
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
    if (is_sending) { ext_led_write(0, 0, 0); return; }   /* LED off while sending */
    ext_led_write(r >= 100, g >= 100, b >= 100);          /* on/off per colour */
}

static void led_off(void)
{
    led_set(0, 0, 0);
}

/* ═══════════════════════════════════════════════════════
 *  LED Task
 *
 *  Priority:
 *    1. ch_display_active (ยังไม่ครบ 5 วิ) → 🔵 Cyan N pulse
 *    2. is_sending                          → ⚪ White blink
 *    3. standby                             → 🟢🟡🟠🔴 Power pulse
 * ═══════════════════════════════════════════════════════ */
static void led_task(void *arg)
{
    for (;;) {

        /* ── Priority 1: Channel display (10 วิ) ── */
        if (ch_display_active) {
            if (esp_timer_get_time() < ch_display_end_us) {
                int n = ch_pulse[ch_idx];
                for (int i = 0; i < n; i++) {
                    led_set(0, 220, 220);   /* 🔵 Cyan */
                    vTaskDelay(pdMS_TO_TICKS(100));
                    led_off();
                    vTaskDelay(pdMS_TO_TICKS(100));
                }
                vTaskDelay(pdMS_TO_TICKS(700));
            } else {
                ch_display_active = false;  /* channel shown 5 s -> show power 5 s */
                pw_display_end_us = esp_timer_get_time() + POWER_DISPLAY_US;
            }
            continue;
        }

        /* ── Priority 2: sending → LED stays OFF (no current, no RF coupling) ── */
        if (is_sending) {
            led_off();
            vTaskDelay(pdMS_TO_TICKS(100));
            continue;
        }

        /* ── Priority 2b: send finished → white blinks for 2 s ── */
        if (esp_timer_get_time() < done_display_end_us) {
            led_set(220, 220, 220);
            vTaskDelay(pdMS_TO_TICKS(150));
            led_off();
            vTaskDelay(pdMS_TO_TICKS(150));
            continue;
        }

        /* ── Priority 3: power code for 5 s after a change, then OFF ── */
        if (esp_timer_get_time() >= pw_display_end_us) {
            led_off();
            vTaskDelay(pdMS_TO_TICKS(100));
            continue;
        }
        {
            int idx  = power_idx;
            int zone = led_zone(idx);
            int n    = led_pulse_count(idx);
            rgb_t c  = zone_color[zone];

            for (int i = 0; i < n; i++) {
                led_set(c.r, c.g, c.b);
                vTaskDelay(pdMS_TO_TICKS(100));
                led_off();
                vTaskDelay(pdMS_TO_TICKS(100));
            }
            vTaskDelay(pdMS_TO_TICKS(700));
        }
    }
}

/* ═══════════════════════════════════════════════════════
 *  Button Task
 *
 *  NC buttons: pressed = GPIO HIGH
 *
 *  Logic:
 *    - b1 && b2 พร้อมกัน  → ตั้ง both_was_pressed = true
 *    - ปล่อยทั้งคู่        → ส่ง BTN_BOTH  (แล้ว reset flag)
 *    - ปล่อย b1 คนเดียว   → BTN1_SHORT   (เฉพาะ !both_was_pressed)
 *    - ปล่อย b2 คนเดียว   → BTN2_SHORT   (เฉพาะ !both_was_pressed)
 * ═══════════════════════════════════════════════════════ */
static void button_task(void *arg)
{
    vTaskDelay(pdMS_TO_TICKS(500));   /* รอ pull-up settle หลัง boot */

    bool b1_prev        = false;
    bool b2_prev        = false;
    bool both_was_pressed = false;

    for (;;) {
        bool b1 = (gpio_get_level(BTN1_GPIO) == 1);
        bool b2 = (gpio_get_level(BTN2_GPIO) == 1);

        /* ── ตั้ง flag เมื่อกดทั้งคู่พร้อมกัน ── */
        if (b1 && b2) {
            both_was_pressed = true;
        }

        /* ── ปล่อยทั้งคู่ หลังกด both → BTN_BOTH ── */
        if (!b1 && !b2 && both_was_pressed) {
            btn_event_t ev = BTN_BOTH;
            xQueueSend(btn_queue, &ev, 0);
            both_was_pressed = false;
        }

        /* ── BTN1 ปล่อย (คนเดียว) → BTN1_SHORT ── */
        if (!b1 && b1_prev && !both_was_pressed) {
            btn_event_t ev = BTN1_SHORT;
            xQueueSend(btn_queue, &ev, 0);
        }

        /* ── BTN2 ปล่อย (คนเดียว) → BTN2_SHORT ── */
        if (!b2 && b2_prev && !both_was_pressed) {
            btn_event_t ev = BTN2_SHORT;
            xQueueSend(btn_queue, &ev, 0);
        }

        b1_prev = b1;
        b2_prev = b2;
        vTaskDelay(pdMS_TO_TICKS(10));
    }
}

/* ═══════════════════════════════════════════════════════
 *  ESP-NOW Callbacks
 * ═══════════════════════════════════════════════════════ */
static void espnow_send_cb(const esp_now_send_info_t *info,
                            esp_now_send_status_t status)
{
    (void)info; (void)status;
}

/* ═══════════════════════════════════════════════════════
 *  Send Task
 * ═══════════════════════════════════════════════════════ */
static void send_task(void *arg)
{
    btn_event_t evt;
    char buf[80];

    for (;;) {
        xQueueReceive(btn_queue, &evt, portMAX_DELAY);

        switch (evt) {

        /* ── BTN2: Cycle power level ── */
        case BTN2_SHORT:
            if (!is_sending) {
                power_idx = (power_idx + 1) % POWER_COUNT;
                int8_t pwr = power_dbm[power_idx];
                set_power_report(power_idx, "TX:POWER");
                pw_display_end_us = esp_timer_get_time() + POWER_DISPLAY_US;
                ESP_LOGI(TAG, "Power → %+d dBm", pwr);
            }
            break;

        /* ── BTN_BOTH: Cycle channel CH1→CH6→CH13→CH1 ── */
        case BTN_BOTH:
            if (!is_sending) {
                ch_idx = (ch_idx + 1) % CHANNEL_COUNT;
                uint8_t new_ch = channel_list[ch_idx];
                esp_wifi_set_channel(new_ch, WIFI_SECOND_CHAN_NONE);

                /* เปิด Cyan display 10 วิ */
                ch_display_active = true;
                ch_display_end_us = esp_timer_get_time() + CH_DISPLAY_US;

                snprintf(buf, sizeof(buf),
                         "CH:CHANGED ch=%u (idx=%d)\r\n", new_ch, ch_idx);
                uart_out(buf);
                ESP_LOGI(TAG, "Channel → CH%u", new_ch);
            }
            break;

        /* ── BTN1: ส่ง 50 วิ ── */
        case BTN1_SHORT:
            if (is_sending) break;    /* กดซ้ำขณะส่ง → ไม่ทำอะไร */
            if (ch_display_active) break;  /* Cyan ยังแสดงอยู่ → ห้ามส่ง */

            {
                is_sending = true;
                int8_t pwr = power_dbm[power_idx];
                uint8_t ch = channel_list[ch_idx];

                /* ตั้ง TX power + report */
                set_power_report(power_idx, "TX:SET");

                snprintf(buf, sizeof(buf),
                         "TX:START power=%+ddBm ch=%u dur=60s\r\n", pwr, ch);
                uart_out(buf);
                ESP_LOGI(TAG, "START 50s @ %+ddBm CH%u", pwr, ch);

                /* ── Send loop — 50 วิ ── */
                uint16_t seq   = 0;
                int64_t  t_end = esp_timer_get_time() + SEND_DURATION_US;

                while (esp_timer_get_time() < t_end && is_sending) {
                    test_packet_t pkt = {0};
                    pkt.seq_num      = seq++;
                    pkt.timestamp_us = (uint32_t)(esp_timer_get_time() & 0xFFFFFFFF);
                    pkt.tx_power_dbm = pwr;
                    pkt.channel      = ch;
                    pkt.mcs_index    = 0;
                    pkt.scenario_id  = 0;
                    pkt.distance_m   = 0.0f;
                    esp_now_send(broadcast_mac, (uint8_t *)&pkt, sizeof(pkt));
                    vTaskDelay(pdMS_TO_TICKS(PKT_INTERVAL_MS));
                }

                /* ส่ง END marker */
                if (is_sending) {
                    test_packet_t end_pkt = {0};
                    end_pkt.seq_num      = SEQ_END;
                    end_pkt.tx_power_dbm = pwr;
                    end_pkt.channel      = ch;
                    esp_now_send(broadcast_mac, (uint8_t *)&end_pkt, sizeof(end_pkt));
                }

                is_sending = false;
                done_display_end_us = esp_timer_get_time() + 2000000LL;  /* 2 s white blinks */
                snprintf(buf, sizeof(buf), "TX:END seq=%u\r\n", seq);
                uart_out(buf);
                ESP_LOGI(TAG, "END — sent %u pkts (%.1f s)",
                         seq, seq * PKT_INTERVAL_MS / 1000.0f);
            }
            break;
        }
    }
}

/* ═══════════════════════════════════════════════════════
 *  WiFi + ESP-NOW Init  (default CH6 = channel_list[1])
 * ═══════════════════════════════════════════════════════ */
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
    ESP_ERROR_CHECK(esp_wifi_set_channel(channel_list[ch_idx], WIFI_SECOND_CHAN_NONE));
    ESP_ERROR_CHECK(esp_wifi_set_max_tx_power(power_raw[0]));  /* +20 */

    ESP_ERROR_CHECK(esp_now_init());
    esp_now_register_send_cb(espnow_send_cb);

    esp_now_peer_info_t peer = {
        .channel = 0,
        .encrypt = false,
        .ifidx   = WIFI_IF_STA,
    };
    memcpy(peer.peer_addr, broadcast_mac, 6);
    ESP_ERROR_CHECK(esp_now_add_peer(&peer));
}

/* ═══════════════════════════════════════════════════════
 *  app_main
 * ═══════════════════════════════════════════════════════ */
void app_main(void)
{
    ESP_ERROR_CHECK(nvs_flash_init());

    /* ── LED Strip ── */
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
    ext_led_init();                 /* external RGB LED */
    led_off();

    /* ── Buttons — input + pull-up ── */
    gpio_config_t btn_cfg = {
        .pin_bit_mask = (1ULL << BTN1_GPIO) | (1ULL << BTN2_GPIO),
        .mode         = GPIO_MODE_INPUT,
        .pull_up_en   = GPIO_PULLUP_ENABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type    = GPIO_INTR_DISABLE,
    };
    gpio_config(&btn_cfg);

    /* ── UART ── */
    uart_config_t uart_cfg = {
        .baud_rate  = UART_BAUD,
        .data_bits  = UART_DATA_8_BITS,
        .parity     = UART_PARITY_DISABLE,
        .stop_bits  = UART_STOP_BITS_1,
        .flow_ctrl  = UART_HW_FLOWCTRL_DISABLE,
    };
    uart_param_config(UART_PORT, &uart_cfg);
    uart_driver_install(UART_PORT, 1024, 0, 0, NULL, 0);

    /* ── WiFi + ESP-NOW ── */
    wifi_espnow_init();

    /* ── Tasks ── */
    btn_queue = xQueueCreate(8, sizeof(btn_event_t));
    xTaskCreate(button_task, "btn",  4096, NULL, 10, NULL);
    xTaskCreate(send_task,   "send", 8192, NULL,  5, NULL);
    xTaskCreate(led_task,    "led",  2048, NULL,  3, NULL);

    ESP_LOGI(TAG, "=== TX Fixed-Power Time Send ===");
    ESP_LOGI(TAG, "BTN1=send 50s | BTN2=cycle power | BTN1+2=cycle channel");
    ESP_LOGI(TAG, "Default: CH%u, +20 dBm", channel_list[ch_idx]);
    uart_out("TX:READY power=+20dBm ch=6\r\n");
}
