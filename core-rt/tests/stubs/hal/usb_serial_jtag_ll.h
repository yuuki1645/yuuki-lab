#pragma once
// Host-only stand-in for the two non-destructive HWCDC kick operations.
#include <stdint.h>
constexpr uint32_t USB_SERIAL_JTAG_INTR_SERIAL_IN_EMPTY=1;
namespace usb_ll_test {
    static bool writable=true;
    static unsigned flushes=0, enables=0;
}
inline bool usb_serial_jtag_ll_txfifo_writable() { return usb_ll_test::writable; }
inline void usb_serial_jtag_ll_txfifo_flush() { ++usb_ll_test::flushes; }
inline void usb_serial_jtag_ll_ena_intr_mask(uint32_t mask) {
    if (mask==USB_SERIAL_JTAG_INTR_SERIAL_IN_EMPTY) ++usb_ll_test::enables;
}
