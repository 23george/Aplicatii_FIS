import struct

MAGIC = b'\xaa\x55'
MAX_PAYLOAD_SIZE = 250_000

# Tipuri de mesaje (1 byte)
MSG_AUTH   = 0x01  # App -> ESP32: parola
MSG_HELLO  = 0x02  # ESP32 -> App: confirmare conectare
MSG_FRAME  = 0x03  # ESP32 -> App: cadru JPEG
MSG_SOUND  = 0x04  # ESP32 -> App: nivel sunet (0-100) + baterie
MSG_ACK    = 0x05  # ESP32 -> App: confirmare comanda
MSG_FLASH  = 0x06  # App -> ESP32: on/off (1 byte) + intensitate (1 byte)
MSG_STREAM = 0x07  # App -> ESP32: 1 = start stream, 0 = stop stream
MSG_CONFIG = 0x08  # App -> ESP32: rezolutie + calitate
MSG_PING   = 0x09  # Ambele sensuri: heartbeat
MSG_PONG   = 0x0A  # Ambele sensuri: raspuns heartbeat


def pack_message(msg_type: int, payload: bytes = b"") -> bytes:
    """Impacheteaza un mesaj in formatul: MAGIC(2B) + TIP(1B) + LUNGIME(4B little-endian) + PAYLOAD."""
    header = MAGIC + struct.pack("<BI", msg_type, len(payload))
    return header + payload
