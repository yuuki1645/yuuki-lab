/**
 * ATOMS3 Lite を FT-SCS の ID 2 としてバスに参加させる。
 *
 * ATOMIC RS485 ベース（受信 GPIO5、送信 GPIO6）。DE はベースが持つ。
 * 自分から送信しない。マスターの PING / READ / WRITE にだけ返事をする。
 * ID 1 のサーボ宛ては捨てる。同時に話すとサーボの応答とぶつかる。
 *
 * READ のアドレス 0 から 3 バイトが、乱数の下位、乱数の上位、ボタン。
 * 乱数は 0〜999 で、約 200 ms ごとに更新する。
 * 表面ボタン（GPIO41、押すと LOW）を押しているあいだ、本体 LED を白く点ける。
 * ボタンの状態は、その返事を作る時点のものを載せる。
 */

#include <Arduino.h>
#include <FastLED.h>

#include "ft_scs.hpp"

static HardwareSerial gBus(1);
static FtBus gFt;

static constexpr int kRs485RxPin = 5;
static constexpr int kRs485TxPin = 6;
static constexpr int kPinButton = 41;
static constexpr int kPinLed = 35;
static constexpr uint8_t kLedBrightness = 48;
static constexpr uint32_t kRandomMs = 200;
static constexpr uint32_t kDebounceMs = 15;

// マスターが読む 3 バイトより少し広く持って、範囲外は 0 で返す。
static uint8_t gReg[8];
static uint16_t gRandomValue = 0;
static bool gRawBtn = false;
static bool gStableBtn = false;
static uint32_t gBtnSinceMs = 0;

static CRGB gLed[1];

static void publish() {
    gReg[0] = (uint8_t)(gRandomValue & 0xFF);
    gReg[1] = (uint8_t)((gRandomValue >> 8) & 0xFF);
    gReg[2] = gStableBtn ? 1 : 0;
}

static void setLed(bool on) {
    gLed[0] = on ? CRGB::White : CRGB::Black;
    FastLED.show();
}

// チャタリングで LED とマスター画面が点滅しないように、同じ状態が続いてから採用する。
static void sampleButton() {
    const bool raw = digitalRead(kPinButton) == LOW;
    if (raw != gRawBtn) {
        gRawBtn = raw;
        gBtnSinceMs = millis();
        return;
    }
    if ((uint32_t)(millis() - gBtnSinceMs) < kDebounceMs) {
        return;
    }
    if (gStableBtn == raw) {
        return;
    }
    gStableBtn = raw;
    setLed(gStableBtn);
    publish();
    Serial.printf("@btn %d\n", gStableBtn ? 1 : 0);
}

static void refreshRandom() {
    gRandomValue = (uint16_t)random(0, 1000);
    publish();
}

static void handle(const FtPacket& in) {
    if (in.inst == kFtPing) {
        gFt.sendStatus(kFtLiteId, 0, nullptr, 0);
        return;
    }
    if (in.inst == kFtRead) {
        if (in.len < 2) {
            return;
        }
        const uint8_t addr = in.data[0];
        const uint8_t len = in.data[1];
        if (len > 16) {
            return;
        }
        // 返事の直前にもう一度載せる。200 ms の更新を待たずにボタンが乗る。
        publish();
        uint8_t data[16];
        for (uint8_t i = 0; i < len; ++i) {
            const uint8_t at = (uint8_t)(addr + i);
            data[i] = at < sizeof(gReg) ? gReg[at] : 0;
        }
        gFt.sendStatus(kFtLiteId, 0, data, len);
        return;
    }
    if (in.inst == kFtWrite) {
        // この試験では値は覚えない。ユニキャストなので、届いたことだけ返す。
        gFt.sendStatus(kFtLiteId, 0, nullptr, 0);
    }
}

void setup() {
    Serial.begin(115200);
    Serial.printf("@hello name=atom-ftscs-slave id=%u rx=%d tx=%d\n", kFtLiteId, kRs485RxPin, kRs485TxPin);
    if (!ftBuilderOk()) {
        Serial.println("@err builder");
    }

    pinMode(kPinButton, INPUT_PULLUP);
    FastLED.addLeds<SK6812, kPinLed, GRB>(gLed, 1);
    FastLED.setBrightness(kLedBrightness);
    // 起動したことだけ一度見せて、ボタンとは区別できるように消す。
    setLed(true);
    delay(150);
    setLed(false);

    randomSeed(esp_random());
    refreshRandom();
    gFt.begin(&gBus, kRs485RxPin, kRs485TxPin);
}

void loop() {
    static uint32_t nextRandomMs = 0;
    const uint32_t now = millis();
    sampleButton();
    if ((uint32_t)(now - nextRandomMs) >= kRandomMs) {
        nextRandomMs = now;
        refreshRandom();
    }

    FtPacket in;
    // 1 周で溜まった分を返す。エコーは pollForMe が捨てる。
    while (gFt.pollForMe(kFtLiteId, &in)) {
        handle(in);
    }
    delay(1);
}
