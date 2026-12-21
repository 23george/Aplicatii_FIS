import struct

MAGIC = b'\xaa\x55'
MAX_PAYLOAD_SIZE = 250_000

MSG_AUTH   = 0x01
MSG_HELLO  = 0x02
MSG_FRAME  = 0x03
MSG_SOUND  = 0x04
MSG_ACK    = 0x05
MSG_FLASH  = 0x06
MSG_STREAM = 0x07
MSG_CONFIG = 0x08
MSG_PING   = 0x09
MSG_PONG   = 0x0A


def pack_message(msg_type: int, payload: bytes = b"") -> bytes:
    header = MAGIC + struct.pack("<BI", msg_type, len(payload))
    return header + payload
