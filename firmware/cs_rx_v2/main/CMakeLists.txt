idf_component_register(
    SRCS "main.c"
    INCLUDE_DIRS "."
    REQUIRES
        esp_wifi
        nvs_flash
        esp_driver_gpio
        esp_driver_uart
        led_strip
        esp_timer
        freertos
        esp_netif
        esp_event
)
