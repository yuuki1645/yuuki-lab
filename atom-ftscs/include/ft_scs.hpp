/**
 * FT-SCS（Feetech SMS）の半二重パケット。
 *
 * 指令も応答も FF FF で始まる。Length は、その次のバイトからチェックサムまでの数。
 * チェックサムは ~(ID + Length + 命令またはエラー + パラメータ) の下位 8bit。
 * 16bit は下位バイトが先。
 *
 * マスターもスレーブも、送ったパケットが自分の受信に戻ることがある（エコー）。
 * 戻った 1 個だけを捨てて、その後ろを相手のパケットとして扱う。
 */

#pragma once

#include <Arduino.h>

#include <string.h>

static constexpr uint8_t kFtServoId = 1;
static constexpr uint8_t kFtLiteId = 2;
static constexpr uint32_t kFtBaud = 115200;

static constexpr uint8_t kFtPing = 0x01;
static constexpr uint8_t kFtRead = 0x02;
static constexpr uint8_t kFtWrite = 0x03;

// サーボの SRAM。目標を書くとトルクが入る。先に現在位置を目標にしてから動かす。
static constexpr uint8_t kFtRegTorque = 40;
static constexpr uint8_t kFtRegAcc = 41;
static constexpr uint8_t kFtRegGoal = 42;
static constexpr uint8_t kFtRegSpeed = 46;
static constexpr uint8_t kFtRegTorqueLimit = 48;
static constexpr uint8_t kFtRegPresent = 56;
static constexpr uint8_t kFtRegFeedbackBlock = 40;
static constexpr uint8_t kFtFeedbackBlockLen = 31;
static constexpr uint8_t kFtTorqueOff = 0;

// Lite が READ で返す並び。0 から 3 バイト読むと乱数とボタンが揃う。
static constexpr uint8_t kFtLiteRegRandom = 0;
static constexpr uint8_t kFtLiteRegButton = 2;
static constexpr uint8_t kFtLiteReadLen = 3;

// 1 回の往復がこの時間を超えたら、その相手はいないものとして次へ進む。
static constexpr uint32_t kFtReplyTimeoutMs = 25;

static constexpr uint16_t kFtPosMax = 4095;

struct FtPacket {
    uint8_t id;
    // 指令なら命令、応答ならエラーバイト。0 は正常。
    uint8_t inst;
    uint8_t data[32];
    uint8_t len;
};

inline uint8_t ftChecksum(uint8_t id, uint8_t length, uint8_t head, const uint8_t* param, uint8_t nparam) {
    unsigned sum = (unsigned)id + length + head;
    for (uint8_t i = 0; i < nparam; ++i) {
        sum += param[i];
    }
    return (uint8_t)(~sum);
}

inline uint16_t ftU16Le(const uint8_t* p) {
    return (uint16_t)p[0] | ((uint16_t)p[1] << 8);
}

// 既知の PING が 0xFB になることだけ見る。サーボには何も送らない。
inline bool ftBuilderOk() {
    const uint8_t length = 2;
    const uint8_t sum = ftChecksum(kFtServoId, length, kFtPing, nullptr, 0);
    return sum == 0xFB;
}

inline size_t ftBuild(uint8_t* out, uint8_t id, uint8_t inst, const uint8_t* param, uint8_t nparam) {
    const uint8_t length = (uint8_t)(nparam + 2);
    out[0] = 0xFF;
    out[1] = 0xFF;
    out[2] = id;
    out[3] = length;
    out[4] = inst;
    for (uint8_t i = 0; i < nparam; ++i) {
        out[5 + i] = param[i];
    }
    out[5 + nparam] = ftChecksum(id, length, inst, param, nparam);
    return (size_t)(6 + nparam);
}

// Optional passive diagnostics. Counters describe bytes accepted by the UART
// driver, not electrical delivery. Normal control leaves the pointer null.
struct FtDiagnostics {
    uint32_t txBytes = 0, rxBytes = 0, frames = 0, echoes = 0;
    uint32_t otherIds = 0, matched = 0, checksumErrors = 0, lengthErrors = 0;
    uint32_t discarded = 0, overflow = 0;
    uint8_t raw[48]{};
    uint8_t rawLen = 0;
    void capture(uint8_t value) {
        ++rxBytes;
        if (rawLen < sizeof(raw)) raw[rawLen++] = value;
    }
    void clearCapture() { rawLen = 0; }
    void rawHex(char (&out)[97]) const {
        static const char digits[] = "0123456789ABCDEF";
        for (unsigned i = 0; i < rawLen; ++i) {
            out[2*i] = digits[raw[i] >> 4];
            out[2*i+1] = digits[raw[i] & 15];
        }
        out[2*rawLen] = 0;
    }
};

// 受信バッファからパケットを 1 つ取り出す。足りなければ false で、続きはバッファに残す。
inline bool ftTakePacket(uint8_t* buf, size_t* n, FtPacket* out, FtDiagnostics* diag = nullptr) {
    size_t i = 0;
    while (i + 4 <= *n) {
        if (buf[i] != 0xFF || buf[i + 1] != 0xFF) {
            ++i;
            continue;
        }
        const uint8_t length = buf[i + 3];
        // パラメータは最大 32。Length は命令とチェックサムを含むので 34 まで。
        if (length < 2 || length > 34) {
            if (diag) ++diag->lengthErrors;
            ++i;
            continue;
        }
        const size_t total = (size_t)length + 4;
        if (i + total > *n) {
            break;
        }
        unsigned sum = (unsigned)buf[i + 2] + length;
        for (uint8_t k = 0; k < length - 1; ++k) {
            sum += buf[i + 4 + k];
        }
        if (buf[i + 3 + length] != (uint8_t)(~sum)) {
            if (diag) ++diag->checksumErrors;
            ++i;
            continue;
        }
        if (diag) { ++diag->frames; diag->discarded += i; }
        out->id = buf[i + 2];
        out->inst = buf[i + 4];
        out->len = (uint8_t)(length - 2);
        if (out->len > 0) {
            memcpy(out->data, buf + i + 5, out->len);
        }
        const size_t rest = *n - (i + total);
        memmove(buf, buf + i + total, rest);
        *n = rest;
        return true;
    }
    if (i > 0) {
        if (diag) diag->discarded += i;
        const size_t rest = *n - i;
        memmove(buf, buf + i, rest);
        *n = rest;
    }
    return false;
}

/**
 * 1 本の UART を半二重で使う。
 * transact はマスター用。自分のエコーを 1 回捨てて、宛先 ID の応答を待つ。
 * pollForMe はスレーブ用。自分のエコーと、他 ID 宛ての通信は捨てる。
 */
class FtBus {
public:
    void observe(FtDiagnostics* diagnostics) { diag_ = diagnostics; }
    void begin(HardwareSerial* bus, int rxPin, int txPin) {
        bus_ = bus;
        lastTxLen_ = 0;
        n_ = 0;
        bus_->setRxBufferSize(256);
        bus_->begin(kFtBaud, SERIAL_8N1, rxPin, txPin);
    }

    // Default is unchanged for every runtime caller. Maintenance may use a
    // longer compile-time reply window without affecting the control loop.
    template<uint32_t ReplyTimeoutMs=kFtReplyTimeoutMs>
    bool transact(uint8_t id, uint8_t inst, const uint8_t* param, uint8_t nparam, FtPacket* reply) {
        uint8_t tx[48];
        const size_t txLen = ftBuild(tx, id, inst, param, nparam);
        reply->id = 0;
        reply->inst = 0;
        reply->len = 0;

        // 前の応答の残りが次の判定に混ざらないように捨てる。バスが静まるのも待つ。
        delayMicroseconds(150);
        if (diag_) { diag_->clearCapture(); diag_->discarded += n_; }
        while (bus_->available() > 0) {
            const int value = bus_->read();
            if (diag_ && value >= 0) { ++diag_->rxBytes; ++diag_->discarded; }
        }
        n_ = 0;
        sendRaw(tx, txLen);

        bool echoSkipped = false;
        const uint32_t start = millis();
        while ((uint32_t)(millis() - start) < ReplyTimeoutMs) {
            pullRx();
            FtPacket pkt;
            while (ftTakePacket(buf_, &n_, &pkt, diag_)) {
                if (!echoSkipped && sameAsLastTx(pkt, tx, txLen)) {
                    if (diag_) ++diag_->echoes;
                    echoSkipped = true;
                    continue;
                }
                // 遅い応答が次の宛先に混ざるのを、ID で落とす。
                if (pkt.id != id) {
                    if (diag_) ++diag_->otherIds;
                    continue;
                }
                if (diag_) ++diag_->matched;
                *reply = pkt;
                return true;
            }
            delayMicroseconds(200);
        }
        return false;
    }

    // 自分宛ての指令が 1 つあれば true。エコーと他 ID はここで消える。
    bool pollForMe(uint8_t myId, FtPacket* inst) {
        pullRx();
        FtPacket pkt;
        while (ftTakePacket(buf_, &n_, &pkt, diag_)) {
            if (sameAsLastTx(pkt, lastTx_, lastTxLen_)) {
                if (diag_) ++diag_->echoes;
                lastTxLen_ = 0;
                continue;
            }
            if (pkt.id != myId) {
                if (diag_) ++diag_->otherIds;
                continue;
            }
            if (diag_) ++diag_->matched;
            *inst = pkt;
            return true;
        }
        return false;
    }

    void sendStatus(uint8_t id, uint8_t err, const uint8_t* data, uint8_t len) {
        uint8_t tx[48];
        if (len > 32) {
            len = 32;
        }
        const size_t txLen = ftBuild(tx, id, err, data, len);
        // マスターのドライバが送信を終えてバスを放すまで待つ。
        delayMicroseconds(100);
        sendRaw(tx, txLen);
    }

private:
    void sendRaw(const uint8_t* tx, size_t txLen) {
        if (txLen > sizeof(lastTx_)) {
            txLen = sizeof(lastTx_);
        }
        memcpy(lastTx_, tx, txLen);
        lastTxLen_ = txLen;
        const size_t sent = bus_->write(tx, txLen);
        if (diag_) diag_->txBytes += sent;
        bus_->flush();
    }

    void pullRx() {
        while (bus_->available() > 0 && n_ < sizeof(buf_)) {
            const int value = bus_->read();
            if (value < 0) break;
            buf_[n_++] = uint8_t(value);
            if (diag_) diag_->capture(uint8_t(value));
        }
        if (n_ >= sizeof(buf_)) {
            if (diag_) { ++diag_->overflow; diag_->discarded += 32; }
            memmove(buf_, buf_ + 32, n_ - 32);
            n_ -= 32;
        }
    }

    // 受信側で組み直したパケットと、送った生バイトが同じならエコー。
    bool sameAsLastTx(const FtPacket& pkt, const uint8_t* tx, size_t txLen) const {
        if (txLen < 6 || tx == nullptr) {
            return false;
        }
        if (pkt.id != tx[2] || pkt.inst != tx[4]) {
            return false;
        }
        if ((size_t)pkt.len + 6 != txLen) {
            return false;
        }
        return pkt.len == 0 || memcmp(pkt.data, tx + 5, pkt.len) == 0;
    }

    HardwareSerial* bus_ = nullptr;
    FtDiagnostics* diag_ = nullptr;
    uint8_t buf_[160] = {};
    size_t n_ = 0;
    uint8_t lastTx_[48] = {};
    size_t lastTxLen_ = 0;
};
