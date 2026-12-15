/*
 * INA219 Current Reader v3 — single fast mode  (review revision, 2026-12-04)
 * ESP32 (generic) — SDA=GPIO26  SCL=GPIO27, INA219 addr 0x40, shunt 0.1 ohm
 *
 * Continuous shunt-only conversion, 12-bit single sample (0.532 ms), PGA /2
 * (+-80 mV = +-800 mA). Every sample is streamed (no averaging on the chip),
 * so the PC gets both the average current and the shape of each TX burst.
 *
 * Serial 921600 baud:
 *   READY
 *   INFO,...
 *   BUS,<mV>,<n>            supply (bus) voltage, 1 s average — at start and on 'B'
 *   S,<t_us>,<raw>          one sample; current_mA = raw * 10 uV / 0.1 ohm = raw * 0.1 mA
 *
 * PC command: 'B' = pause ~1 s, measure the bus voltage, print BUS, resume.
 */
#include <Wire.h>

#define SDA_PIN      26
#define SCL_PIN      27
#define INA_ADDR     0x40
#define BAUD         921600
#define PERIOD_US    540            /* read slightly slower than the 532 us conversion */

#define REG_CONFIG   0x00
#define REG_SHUNT    0x01
#define REG_BUS      0x02

/* BRNG=32V | PG=/2 | BADC=12bit | SADC=12bit x1 | shunt continuous  */
#define CFG_FAST  (0x2000 | 0x0800 | (0x3 << 7) | (0x3 << 3) | 0x5)
/* BRNG=32V | PG=/2 | BADC=128 avg | SADC=12bit x1 | shunt+bus continuous */
#define CFG_BUS   (0x2000 | 0x0800 | (0xF << 7) | (0x3 << 3) | 0x7)

static void wr16(uint8_t reg, uint16_t v) {
    Wire.beginTransmission(INA_ADDR);
    Wire.write(reg); Wire.write(v >> 8); Wire.write(v & 0xFF);
    Wire.endTransmission();
}

static bool rd16(uint8_t reg, uint16_t *v) {
    Wire.beginTransmission(INA_ADDR);
    Wire.write(reg);
    if (Wire.endTransmission(false) != 0) return false;
    if (Wire.requestFrom((uint8_t)INA_ADDR, (uint8_t)2) != 2) return false;
    *v = ((uint16_t)Wire.read() << 8) | Wire.read();
    return true;
}

static void measure_bus(void) {
    wr16(REG_CONFIG, CFG_BUS);
    delay(80);                                    /* first averaged result */
    uint32_t t_end = millis() + 1000;
    float sum = 0; int n = 0;
    while (millis() < t_end) {
        uint16_t b;
        if (rd16(REG_BUS, &b) && (b & 0x0002)) {   /* new conversion ready */
            sum += (b >> 3) * 4.0f;
            n++;
        }
        delay(10);
    }
    Serial.printf("BUS,%.1f,%d\n", n ? sum / n : -1.0f, n);
    wr16(REG_CONFIG, CFG_FAST);
    delay(2);
}

static uint32_t t0, next_t;

void setup() {
    Serial.setTxBufferSize(8192);
    Serial.begin(BAUD);
    delay(200);
    Wire.begin(SDA_PIN, SCL_PIN);
    Wire.setClock(400000);
    Wire.beginTransmission(INA_ADDR);
    if (Wire.endTransmission() != 0) {
        Serial.println("ERROR:INA219_NOT_FOUND");
        while (1) delay(1000);
    }
    Serial.println("READY");
    Serial.println("INFO,v3,shunt_only,12bit_x1_532us,PGA_80mV,LSB_0.1mA,period_us=540");
    measure_bus();
    t0 = micros();
    next_t = t0;
}

void loop() {
    if (Serial.available()) {
        int c = Serial.read();
        if (c == 'B') { measure_bus(); next_t = micros(); }
    }
    uint32_t now = micros();
    if ((int32_t)(now - next_t) < 0) return;
    next_t += PERIOD_US;
    if ((int32_t)(now - next_t) > 5 * PERIOD_US) next_t = now + PERIOD_US;   /* fell behind */
    uint16_t sh;
    if (!rd16(REG_SHUNT, &sh)) return;
    Serial.printf("S,%lu,%d\n", (unsigned long)(now - t0), (int16_t)sh);
}
