import io
import math
import time
import struct
import socketserver
from PIL import Image, ImageDraw
from protocol import (
    MAGIC, MAX_PAYLOAD_SIZE,
    MSG_AUTH, MSG_HELLO, MSG_FRAME, MSG_SOUND, MSG_ACK,
    MSG_FLASH, MSG_STREAM, MSG_PING, MSG_PONG,
    pack_message,
)

HOST = "127.0.0.1"
PORT = 8888
EXPECTED_PASSWORD = "babycam123"


def generate_test_jpeg(frame_idx: int, flash_on: bool, sound_lvl: int) -> bytes:
    """Genereaza o imagine JPEG animata (simuleaza fluxul video de la OV5640)."""
    bg_color = (245, 235, 210) if flash_on else (35, 42, 55)
    img = Image.new("RGB", (480, 360), color=bg_color)
    draw = ImageDraw.Draw(img)

    # Cerc care se misca ca sa vezi ca stream-ul e live
    cx = int(240 + 130 * math.sin(frame_idx * 0.12))
    cy = int(180 + 70 * math.cos(frame_idx * 0.09))
    draw.ellipse((cx - 35, cy - 35, cx + 35, cy + 35), fill=(255, 130, 28))

    text_color = (20, 20, 20) if flash_on else (240, 240, 240)
    draw.text((20, 20), f"SIMULATOR ESP32-CAM | Cadru #{frame_idx}", fill=text_color)
    draw.text((20, 45), f"Blitz: {'PORNIT' if flash_on else 'OPRIT'} | Sunet: {sound_lvl}%", fill=text_color)

    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=75)
    return buf.getvalue()


class MockESP32Handler(socketserver.BaseRequestHandler):
    def handle(self):
        print(f"[SIMULATOR] Aplicatie conectata de la {self.client_address}")
        self.request.settimeout(0.05)

        buf = bytearray()
        authenticated = False
        streaming = False
        flash_on = False
        frame_idx = 0
        last_sound = 0.0
        last_frame = 0.0

        try:
            while True:
                # 1. Citim comenzile venite din aplicatia Kivy
                try:
                    data = self.request.recv(4096)
                    if not data:
                        break
                    buf.extend(data)
                except TimeoutError:
                    pass

                # 2. Parsam pachetele primite
                while True:
                    idx = buf.find(MAGIC)
                    if idx == -1:
                        if len(buf) > 1:
                            del buf[:-1]
                        break
                    if idx > 0:
                        del buf[:idx]
                    if len(buf) < 7:
                        break
                    msg_type, length = struct.unpack_from("<BI", buf, 2)
                    if length > MAX_PAYLOAD_SIZE:
                        del buf[:2]
                        continue
                    if len(buf) < 7 + length:
                        break
                    payload = bytes(buf[7:7 + length])
                    del buf[:7 + length]

                    if msg_type == MSG_AUTH:
                        pwd = payload.decode("utf-8", errors="ignore")
                        if pwd == EXPECTED_PASSWORD:
                            authenticated = True
                            print("[SIMULATOR] Parola AUTH corecta -> trimit HELLO")
                            # Acelasi format ca firmware-ul v1.2; IP-ul de acasa ramane gol,
                            # ca aplicatia sa nu retina 127.0.0.1 drept adresa camerei
                            self.request.sendall(pack_message(MSG_HELLO, b"v1.2-sim;CAM-SIM1;"))
                        else:
                            print("[SIMULATOR] Parola AUTH gresita! Inchid conexiunea.")
                            return

                    elif authenticated and msg_type == MSG_STREAM:
                        streaming = (len(payload) >= 1 and payload[0] == 1)
                        print(f"[SIMULATOR] Stream video: {'PORNIT' if streaming else 'OPRIT'}")

                    elif authenticated and msg_type == MSG_FLASH:
                        flash_on = (len(payload) >= 1 and payload[0] == 1)
                        print(f"[SIMULATOR] Blitz setat pe: {'ON' if flash_on else 'OFF'}")
                        self.request.sendall(pack_message(MSG_ACK))

                    elif authenticated and msg_type == MSG_PING:
                        self.request.sendall(pack_message(MSG_PONG))

                if not authenticated:
                    continue

                now = time.monotonic()

                # 3. Trimitem nivelul de sunet la fiecare 250ms (simulam si un plans periodic)
                if now - last_sound >= 0.25:
                    last_sound = now
                    # Din 25 in 25 de secunde simuleaza un plans (nivel ~80) timp de 4 secunde
                    cycle = int(now) % 25
                    sound_lvl = 82 if 15 <= cycle <= 19 else int(20 + 15 * abs(math.sin(now)))
                    battery_pct = 88
                    voltage_centi = 395  # 3.95V
                    sound_payload = struct.pack("<BBH", sound_lvl, battery_pct, voltage_centi)
                    self.request.sendall(pack_message(MSG_SOUND, sound_payload))

                # 4. Daca ecranul Camera e deschis, trimitem ~15 cadre JPEG pe secunda (ca placa)
                if streaming and (now - last_frame >= 0.066):
                    last_frame = now
                    frame_idx += 1
                    jpg = generate_test_jpeg(frame_idx, flash_on, sound_lvl)
                    self.request.sendall(pack_message(MSG_FRAME, jpg))

        except ConnectionError:   # include si ConnectionAbortedError (Windows, la inchiderea aplicatiei)
            pass
        finally:
            print("[SIMULATOR] Aplicatia s-a deconectat.")


class ThreadedTCPServer(socketserver.ThreadingMixIn, socketserver.TCPServer):
    allow_reuse_address = True
    daemon_threads = True


if __name__ == "__main__":
    print(f"=== Simulator ESP32-CAM pornit pe {HOST}:{PORT} ===")
    print("Astept conexiunea din aplicatia Kivy (main.py)...")
    with ThreadedTCPServer((HOST, PORT), MockESP32Handler) as server:
        server.serve_forever()
