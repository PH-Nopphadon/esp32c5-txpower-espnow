/*
 * TX power readback test (reviewer M3) -- ESP32-C5, ESP-IDF v6.x
 * No instrument needed. Open the serial monitor (115200) and copy the CSV lines.
 *
 * For every requested setting (+20 ... -20 dBm, 4 dB steps) it prints:
 *   pass, req_dBm, raw_sent, return_code, readback_raw, readback_dBm
 *
 * pass A = exactly like firmware/tx_fixed_send (spectrum + current):
 *          raw = dBm*4, no clamp, descending order, no reset in between
 * pass B = same values, but +20 dBm (raw 80) is set before each request,
 *          to see whether a rejected value keeps the previous power
 * pass C = exactly like the case-study sweep firmware:
 *          raw = dBm*4 clamped to [8, 84]
 * pass D = every raw value 8..84 (full mapping table of this chip/IDF)
 */
#include <stdio.h>
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "esp_system.h"
#include "esp_err.h"
#include "esp_wifi.h"
#include "esp_now.h"
#include "esp_event.h"
#include "esp_netif.h"
#include "nvs_flash.h"

static const int8_t req_dbm[11] = {20, 16, 12, 8, 4, 0, -4, -8, -12, -16, -20};

static void report(const char *pass, int req, int8_t raw)
{
    esp_err_t err = esp_wifi_set_max_tx_power(raw);
    int8_t rb = 0;
    esp_err_t gerr = esp_wifi_get_max_tx_power(&rb);
    printf("CSV,%s,%d,%d,%s,%d,%.2f,%s\n", pass, req, raw, esp_err_to_name(err),
           rb, rb * 0.25f, esp_err_to_name(gerr));
    vTaskDelay(pdMS_TO_TICKS(50));
}

void app_main(void)
{
    esp_err_t r = nvs_flash_init();
    if (r == ESP_ERR_NVS_NO_FREE_PAGES || r == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        ESP_ERROR_CHECK(nvs_flash_init());
    }
    ESP_ERROR_CHECK(esp_netif_init());
    ESP_ERROR_CHECK(esp_event_loop_create_default());
    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&cfg));
    ESP_ERROR_CHECK(esp_wifi_set_storage(WIFI_STORAGE_RAM));
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));
    ESP_ERROR_CHECK(esp_wifi_start());
    ESP_ERROR_CHECK(esp_wifi_set_channel(6, WIFI_SECOND_CHAN_NONE));
    ESP_ERROR_CHECK(esp_now_init());

    vTaskDelay(pdMS_TO_TICKS(2000));
    printf("INFO,IDF,%s\n", esp_get_idf_version());
    int8_t rb0 = 0;
    esp_wifi_get_max_tx_power(&rb0);
    printf("INFO,default_readback_raw,%d,%.2f dBm\n", rb0, rb0 * 0.25f);
    printf("CSV,pass,req_dBm,raw_sent,set_return,readback_raw,readback_dBm,get_return\n");

    for (int i = 0; i < 11; i++)                       /* pass A */
        report("A", req_dbm[i], (int8_t)(req_dbm[i] * 4));

    for (int i = 0; i < 11; i++) {                     /* pass B */
        esp_wifi_set_max_tx_power(80);
        report("B", req_dbm[i], (int8_t)(req_dbm[i] * 4));
    }

    for (int i = 0; i < 11; i++) {                     /* pass C */
        int raw = req_dbm[i] * 4;
        if (raw < 8) raw = 8;
        if (raw > 84) raw = 84;
        report("C", req_dbm[i], (int8_t)raw);
    }

    for (int raw = 8; raw <= 84; raw++)                /* pass D */
        report("D", -99, (int8_t)raw);

    printf("INFO,done\n");
}
