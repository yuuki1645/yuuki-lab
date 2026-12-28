#pragma once
// USB CDC frame: AA55 | type:u8 | length:u16 LE | payload | CRC16 LE.
#include <stddef.h>
#include <stdint.h>
#include <string.h>
static constexpr uint8_t kUsbMagic0 = 0xAA;
static constexpr uint8_t kUsbMagic1 = 0x55;
static constexpr uint16_t kUsbMaxPayload = 512;
static constexpr uint8_t kUsbFrameOverhead = 7;

inline uint16_t usbCrc16(const uint8_t* data, size_t n) {
    uint16_t crc = 0xFFFF;
    for (size_t i = 0; i < n; ++i) {
        crc = static_cast<uint16_t>(crc ^ (static_cast<uint16_t>(data[i]) << 8));
        for (int b = 0; b < 8; ++b) {
            if (crc & 0x8000u) {
                crc = static_cast<uint16_t>((crc << 1) ^ 0x1021u);
            } else {
                crc = static_cast<uint16_t>(crc << 1);
            }
        }
    }
    return crc;
}

/** type+len16+payload を buf に組む。戻り値は総バイト数。失敗時 0。 */
inline size_t usbBuildFrame(uint8_t* buf, size_t cap, uint8_t type,
                            const void* payload, uint16_t len) {
    const size_t total = static_cast<size_t>(kUsbFrameOverhead) + static_cast<size_t>(len);
    if (cap < total || len > kUsbMaxPayload) {
        return 0;
    }
    buf[0] = kUsbMagic0;
    buf[1] = kUsbMagic1;
    buf[2] = type;
    buf[3] = static_cast<uint8_t>(len & 0xFFu);
    buf[4] = static_cast<uint8_t>(len >> 8);
    if (len > 0 && payload != nullptr) {
        memcpy(buf + 5, payload, len);
    }
    const uint16_t crc = usbCrc16(buf + 2, static_cast<size_t>(3) + len);
    buf[5 + len] = static_cast<uint8_t>(crc & 0xFFu);
    buf[6 + len] = static_cast<uint8_t>(crc >> 8);
    return total;
}
