"""Exercise USB loss without changing liveness or requiring a COM port."""
import unittest

from test_ver002_v20 import v, p, sample, encode_frame


def report(boot=42, minimum=1500):
    return encode_frame(v.USB_TX, v.TX_STRUCT.pack(
        20, boot, 2, 5, 3000, 1, 2048, minimum, *([10, 2, 1]*7)))


class UsbStream(unittest.TestCase):
    def test_fragmentation_and_loss(self):
        data = sample(1) + report() + sample(2)
        for size in (1, 16, 63, 64, 65, 128, 512, 1024):
            parser = v.FrameParser()
            frames = []
            for i in range(0, len(data), size):
                frames.extend(parser.feed(data[i:i+size], 0))
            self.assertEqual([k for k, _ in frames], [33, 35, 39, 33, 35])
            self.assertEqual(parser.rx_bytes, len(data))
            self.assertEqual(parser.dropped_bytes, 0)
        for size in range(1, 65):
            for offset in (0, 64, 313-size):
                parser = v.FrameParser()
                frames = parser.feed(data[:offset]+data[offset+size:], 0)
                self.assertEqual([k for k, _ in frames], [35, 39, 33, 35])
                self.assertEqual(parser.dropped_bytes, 313-size)
                self.assertEqual(parser.crc_by_type.get(p.SNAPSHOT, 0), int(offset != 0))

    def test_report_validation(self):
        with self.assertRaises(ValueError):
            v.decode_usb_tx(report(minimum=2049)[5:-2])
