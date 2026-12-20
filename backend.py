import time
import queue
import struct
import threading
import serial
from protocol import (
    MAGIC, MAX_PAYLOAD_SIZE,
    MSG_AUTH, MSG_HELLO, MSG_FRAME, MSG_SOUND, MSG_ACK,
    MSG_FLASH, MSG_STREAM, MSG_PING, MSG_PONG,
    pack_message,
)


class CryDetector:
    """Detecteaza plansul bebelusului pe baza pragului, duratei si cooldown-ului."""
    def __init__(self, threshold=65.0, hold_seconds=2.5, cooldown_seconds=15.0):
        self.threshold = threshold
        self.hold_seconds = hold_seconds
        self.cooldown_seconds = cooldown_seconds
        self._above_since = None
        self._last_alert_time = 0.0

    def update(self, level: float) -> bool:
        now = time.monotonic()
        if level >= self.threshold:
            if self._above_since is None:
                self._above_since = now
            elif (now - self._above_since) >= self.hold_seconds:
                if (now - self._last_alert_time) >= self.cooldown_seconds:
                    self._last_alert_time = now
                    self._above_since = None
                    return True
        else:
            self._above_since = None
        return False


class BabyCamBackend:
    """Gestioneaza conexiunea WiFi prin pyserial (socket://IP:port) pe un thread separat."""
    def __init__(self, host="127.0.0.1", port=8888, password="babycam123"):
        self.host = host
        self.port = port
        self.password = password

        self._ser = None
        self._write_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread = None

        self.connected = False
        self._stream_requested = False

        # Identitatea camerei, primita in HELLO ("v1.1;CAM-3F1A")
        self.camera_fw = None
        self.camera_serial = None

        # Cozi thread-safe catre UI-ul Kivy
        self.latest_frame = None
        self._frame_lock = threading.Lock()
        self.sensor_queue = queue.Queue(maxsize=10)
        self.alert_queue = queue.Queue(maxsize=5)

        # Confirmare ACK pentru comenzi (ex: blitz)
        self._ack_event = threading.Event()
        self.cry_detector = CryDetector(threshold=65.0, hold_seconds=2.0, cooldown_seconds=10.0)

    @property
    def url(self):
        return f"socket://{self.host}:{self.port}"

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run_loop, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop_event.set()
        self._close_serial()

    def _close_serial(self):
        self.connected = False
        with self._write_lock:
            if self._ser is not None:
                try:
                    self._ser.close()
                except Exception:
                    pass
                self._ser = None

    def _send_packet(self, msg_type: int, payload: bytes = b"") -> bool:
        packet = pack_message(msg_type, payload)
        with self._write_lock:
            if self._ser is None:
                return False
            try:
                self._ser.write(packet)
                self._ser.flush()
                return True
            except Exception:
                return False

    def set_stream(self, enabled: bool):
        self._stream_requested = enabled
        self._send_packet(MSG_STREAM, b"\x01" if enabled else b"\x00")

    def set_flash(self, state: bool, intensity: int = 200, timeout: float = 0.6) -> bool:
        """Trimite comanda de blitz si asteapta ACK de la placa."""
        self._ack_event.clear()
        payload = bytes([1 if state else 0, max(0, min(255, intensity))])
        if not self._send_packet(MSG_FLASH, payload):
            return False
        return self._ack_event.wait(timeout=timeout)

    def get_latest_frame(self):
        """Preia si consuma cel mai nou cadru JPEG (arunca cadrele vechi)."""
        with self._frame_lock:
            frame = self.latest_frame
            self.latest_frame = None
            return frame

    def _run_loop(self):
        """Bucla principala: conectare, autentificare, citire pachete si reconectare automata."""
        while not self._stop_event.is_set():
            try:
                print(f"[backend] ma conectez la {self.url} ...")
                ser = serial.serial_for_url(self.url, timeout=0.5, write_timeout=1.0)
                print("[backend] conexiune TCP deschisa, trimit AUTH")
                with self._write_lock:
                    self._ser = ser

                # Trimitem imediat pachetul AUTH cu parola
                if not self._send_packet(MSG_AUTH, self.password.encode("utf-8")):
                    raise serial.SerialException("Nu s-a putut trimite AUTH")

                buf = bytearray()
                last_rx = time.monotonic()
                last_ping = time.monotonic()

                while not self._stop_event.is_set():
                    chunk = ser.read(4096)
                    now = time.monotonic()

                    if chunk:
                        last_rx = now
                        buf.extend(chunk)
                        self._parse_buffer(buf)
                    else:
                        # Trimitem PING periodic la fiecare 2 secunde
                        if now - last_ping >= 2.0:
                            if not self._send_packet(MSG_PING):
                                raise serial.SerialException("Conexiune pierduta la PING")
                            last_ping = now

                        # Daca nu am primit nimic timp de 6 secunde -> conexiune moarta
                        if now - last_rx > 6.0:
                            raise serial.SerialException("Heartbeat timeout")

            except Exception as e:
                if not self._stop_event.is_set():   # la inchiderea aplicatiei nu e o eroare
                    print(f"[backend] conexiune pierduta: {e!r} -> reincerc in 1.5 s")
                self._close_serial()
                with self._frame_lock:
                    self.latest_frame = None
                # Asteptam 1.5s inainte de reconectare automata
                for _ in range(15):
                    if self._stop_event.is_set():
                        return
                    time.sleep(0.1)

    def _parse_buffer(self, buf: bytearray):
        """Extrage toate pachetele valide din bufferul continuu de bytes."""
        while True:
            idx = buf.find(MAGIC)
            if idx == -1:
                # Pastram ultimul byte in caz ca e inceputul lui MAGIC (0xAA)
                if len(buf) > 1:
                    del buf[:-1]
                return

            if idx > 0:
                del buf[:idx]

            # Header complet = 2 bytes MAGIC + 1 byte TIP + 4 bytes LUNGIME = 7 bytes
            if len(buf) < 7:
                return

            msg_type, length = struct.unpack_from("<BI", buf, 2)

            # Protectie impotriva unui header corupt
            if length > MAX_PAYLOAD_SIZE:
                del buf[:2]
                continue

            total_len = 7 + length
            if len(buf) < total_len:
                return

            payload = bytes(buf[7:total_len])
            del buf[:total_len]

            self._handle_packet(msg_type, payload)

    def _handle_packet(self, msg_type: int, payload: bytes):
        if msg_type == MSG_HELLO:
            text = payload.decode("utf-8", errors="ignore")
            parts = text.split(";")
            self.camera_fw = parts[0] or None
            self.camera_serial = parts[1] if len(parts) > 1 and parts[1] else None
            self.connected = True
            print(f"[backend] HELLO primit: firmware {self.camera_fw}, camera {self.camera_serial}")
            # Daca utilizatorul era deja in ecranul Camera, repornim stream-ul
            if self._stream_requested:
                self.set_stream(True)

        elif msg_type == MSG_FRAME:
            self.connected = True
            with self._frame_lock:
                self.latest_frame = payload

        elif msg_type == MSG_SOUND:
            self.connected = True
            # Format payload SOUND: 1 byte nivel sunet (0-100), optional 1 byte baterie (0-100) + 2 bytes tensiune*100
            if len(payload) >= 1:
                sound_level = float(payload[0])
                # Fara valori de la placa nu inventam bateria: None = necunoscut
                battery_pct = int(payload[1]) if len(payload) >= 2 else None
                voltage = (struct.unpack_from("<H", payload, 2)[0] / 100.0) if len(payload) >= 4 else None

                data = {
                    "sound_active": True,
                    "sound_level": sound_level,
                    "battery_percent": battery_pct,
                    "battery_voltage": voltage,
                }
                if self.sensor_queue.full():
                    try:
                        self.sensor_queue.get_nowait()
                    except queue.Empty:
                        pass
                self.sensor_queue.put_nowait(data)

                if self.cry_detector.update(sound_level):
                    if not self.alert_queue.full():
                        self.alert_queue.put_nowait(sound_level)

        elif msg_type == MSG_ACK:
            self._ack_event.set()

        elif msg_type == MSG_PING:
            self._send_packet(MSG_PONG)
