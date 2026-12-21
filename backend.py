import time
import queue
import socket
import struct
import threading
from protocol import (
    MAGIC, MAX_PAYLOAD_SIZE,
    MSG_AUTH, MSG_HELLO, MSG_FRAME, MSG_SOUND, MSG_ACK,
    MSG_FLASH, MSG_STREAM, MSG_PING, MSG_PONG,
    pack_message,
)

CONNECT_TIMEOUT = 2.0
SILENCE_TIMEOUT = 6.0
RETRY_PAUSE = 1.5

CRY_LEVEL = 65
CRY_SECONDS = 2.0
CRY_PAUSE = 10.0


class BabyCamBackend:
    def __init__(self, host="127.0.0.1", port=8888, password="babycam123", hosts=None):
        self.hosts = list(dict.fromkeys(hosts or [host]))
        self.host = self.hosts[0]
        self.port = port
        self.password = password

        self.connected = False
        self.camera_fw = None
        self.camera_serial = None
        self.camera_lan_ip = None

        self.latest_frame = None
        self.sensor_queue = queue.Queue(maxsize=10)
        self.alert_queue = queue.Queue(maxsize=5)

        self._sock = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._ack = threading.Event()
        self._stream_on = False
        self._loud_since = None
        self._last_alert = -CRY_PAUSE


    def start(self):
        self._stop.clear()
        threading.Thread(target=self._run, daemon=True).start()

    def stop(self):
        self._stop.set()
        self._close()

    def set_stream(self, on: bool):
        self._stream_on = on
        self._send(MSG_STREAM, bytes([1 if on else 0]))

    def set_flash(self, on: bool, intensity: int = 200, timeout: float = 1.5) -> bool:
        self._ack.clear()
        if not self._send(MSG_FLASH, bytes([1 if on else 0, max(0, min(255, intensity))])):
            return False
        return self._ack.wait(timeout)

    def get_latest_frame(self):
        with self._lock:
            frame, self.latest_frame = self.latest_frame, None
        return frame


    def _run(self):
        while not self._stop.is_set():
            for host in list(self.hosts):
                if self._stop.is_set():
                    return
                try:
                    self._session(host)
                except OSError as e:
                    if not self._stop.is_set():
                        print(f"[backend] {host}:{self.port} -> {e}")
                finally:
                    self._close()
            self._stop.wait(RETRY_PAUSE)

    def _session(self, host):
        print(f"[backend] ma conectez la {host}:{self.port} ...")
        sock = socket.create_connection((host, self.port), timeout=CONNECT_TIMEOUT)
        sock.settimeout(SILENCE_TIMEOUT)
        with self._lock:
            self._sock = sock
        self.host = host
        self._send(MSG_AUTH, self.password.encode("utf-8"))

        while not self._stop.is_set():
            header = self._read(sock, 7)
            if header[:2] != MAGIC:
                raise OSError("pachet stricat")
            msg_type, length = struct.unpack_from("<BI", header, 2)
            if length > MAX_PAYLOAD_SIZE:
                raise OSError("pachet prea mare")
            self._handle(msg_type, self._read(sock, length))

    @staticmethod
    def _read(sock, n):
        data = bytearray()
        while len(data) < n:
            chunk = sock.recv(n - len(data))
            if not chunk:
                raise OSError("camera a inchis conexiunea")
            data += chunk
        return bytes(data)

    def _send(self, msg_type, payload=b""):
        with self._lock:
            if self._sock is None:
                return False
            try:
                self._sock.sendall(pack_message(msg_type, payload))
                return True
            except OSError:
                return False

    def _close(self):
        self.connected = False
        with self._lock:
            if self._sock is not None:
                self._sock.close()
                self._sock = None
            self.latest_frame = None


    def _handle(self, msg_type, payload):
        if msg_type == MSG_HELLO:
            fw, serial_no, lan_ip = (payload.decode("utf-8", "ignore").split(";") + ["", ""])[:3]
            self.camera_fw, self.camera_serial, self.camera_lan_ip = fw or None, serial_no or None, lan_ip or None
            self.connected = True
            print(f"[backend] HELLO de la {self.host}: {fw}, {serial_no or '-'}, IP acasa {lan_ip or '-'}")
            if lan_ip and lan_ip not in self.hosts:
                self.hosts.insert(0, lan_ip)
            if self._stream_on:
                self.set_stream(True)

        elif msg_type == MSG_FRAME:
            with self._lock:
                self.latest_frame = payload

        elif msg_type == MSG_SOUND and payload:
            level = payload[0]
            battery = payload[1] if len(payload) >= 2 else None
            voltage = struct.unpack_from("<H", payload, 2)[0] / 100 if len(payload) >= 4 else None
            self._put(self.sensor_queue, {"sound_active": True, "sound_level": float(level),
                                          "battery_percent": battery, "battery_voltage": voltage})
            self._check_crying(level)

        elif msg_type == MSG_ACK:
            self._ack.set()

        elif msg_type == MSG_PING:
            self._send(MSG_PONG)

    def _check_crying(self, level):
        now = time.monotonic()
        if level < CRY_LEVEL:
            self._loud_since = None
            return
        if self._loud_since is None:
            self._loud_since = now
        if now - self._loud_since >= CRY_SECONDS and now - self._last_alert >= CRY_PAUSE:
            self._last_alert = now
            self._loud_since = None
            self._put(self.alert_queue, level)

    @staticmethod
    def _put(q, item):
        if q.full():
            try:
                q.get_nowait()
            except queue.Empty:
                pass
        q.put_nowait(item)
