"""AA55/length/CRC16 shared USB framing (no legacy commands)."""
MAGIC = b"\xAA\x55"
FRAME_OVERHEAD = 7
MAX_PAYLOAD = 512

def crc16(data: bytes) -> int:
    """CRC-16-CCITT（初期値 0xFFFF）。ファーム usbCrc16 と同じ。"""
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            if crc & 0x8000:
                crc = ((crc << 1) ^ 0x1021) & 0xFFFF
            else:
                crc = (crc << 1) & 0xFFFF
    return crc


def encode_frame(msg_type: int, payload: bytes = b"") -> bytes:
    """type+payload を 1 フレームにする（len は LE uint16）。"""
    if len(payload) > MAX_PAYLOAD:
        raise ValueError("payload too long")
    plen = len(payload)
    head = bytes((msg_type, plen & 0xFF, (plen >> 8) & 0xFF)) + payload
    c = crc16(head)
    return MAGIC + head + bytes((c & 0xFF, c >> 8))


