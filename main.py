import io
import os
import json
import time
import ctypes
import threading
import queue
from backend import BabyCamBackend

# Dezactivează scalarea DPI din Windows pentru randare 1:1 fără pixelare
try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

# Configurare dimensiune fixă fereastră (raport 402:874 din Figma)
from kivy.config import Config
Config.set('graphics', 'width', '368')
Config.set('graphics', 'height', '800')
Config.set('graphics', 'resizable', '0')
Config.set('graphics', 'multisamples', '4')

from PIL import Image as PILImage, ImageOps
from kivy.app import App
from kivy.lang import Builder
from kivy.clock import Clock
from kivy.utils import get_color_from_hex
from kivy.properties import StringProperty, BooleanProperty, ListProperty, NumericProperty
from kivy.uix.image import Image
from kivy.uix.widget import Widget
from kivy.uix.floatlayout import FloatLayout
from kivy.uix.behaviors import ButtonBehavior
from kivy.uix.screenmanager import Screen, SlideTransition, FadeTransition
from kivy.graphics import Color, Line, Ellipse, RoundedRectangle
from kivy.graphics.texture import Texture

# Parametri de conexiune ESP32-CAM (pentru simulator: 127.0.0.1, pentru placa reala: 192.168.4.1)
# Placa reala: 192.168.4.1 (implicit). Simulator: setati BABYCAM_HOST=127.0.0.1 inainte de pornire.
ESP32_HOST = os.environ.get("BABYCAM_HOST", "192.168.4.1")
ESP32_PORT = 8888

DEBUG_HITBOXES = False


def resolve_asset(*candidates):
    """Returnează primul fișier de imagine găsit din lista de variante."""
    for name in candidates:
        if os.path.exists(name):
            return name
    print(f"[ATENTIE] Nu am gasit niciunul din fisierele: {candidates}")
    return candidates[0]


START_BG = resolve_asset('start_bg.png', 'iPhone 17 - 2.png')
HOME_BG = resolve_asset('home_bg (1).png', 'home_bg.png', 'fundal1.png')
CAMERA_BG = resolve_asset('camera_bg.png')


# ==========================================
# WIDGET-URI GRAFICE PERSONALIZATE
# ==========================================

class CrispImage(Image):
    """Redimensionează imaginile de fundal cu Pillow (Lanczos) la rezoluția exactă a ferestrei."""
    crisp_source = StringProperty("")

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.bind(size=self._reload_crisp, crisp_source=self._reload_crisp)

    def _reload_crisp(self, *args):
        w, h = int(self.width), int(self.height)
        if w <= 1 or h <= 1 or not self.crisp_source or not os.path.exists(self.crisp_source):
            return
        pil_img = PILImage.open(self.crisp_source).convert("RGBA")
        pil_img = pil_img.resize((w, h), PILImage.Resampling.LANCZOS)
        pil_img = pil_img.transpose(PILImage.FLIP_TOP_BOTTOM)

        tex = Texture.create(size=(w, h), colorfmt="rgba")
        tex.blit_buffer(pil_img.tobytes(), colorfmt="rgba", bufferfmt="ubyte")
        tex.min_filter = "linear"
        tex.mag_filter = "linear"
        self.texture = tex


class HitButton(ButtonBehavior, Widget):
    """Zonă tactilă transparentă plasată peste butoanele desenate în Figma."""
    radius_val = ListProperty([24])
    is_pill = BooleanProperty(False)
    active = BooleanProperty(False)
    debug_mode = BooleanProperty(DEBUG_HITBOXES)


class CameraFeedWidget(FloatLayout):
    """Afișează cadrele primite din stream-ul MJPEG într-un chenar cu colțuri rotunjite."""
    error_mode = BooleanProperty(True)
    corner_radius = NumericProperty(28)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._texture = None
        self._tex_size = (0, 0)
        self.bind(pos=self._redraw, size=self._redraw, error_mode=self._redraw)

    def update_frame(self, rgba_bytes, w, h):
        self.error_mode = False
        if self._texture is None or self._tex_size != (w, h):
            self._texture = Texture.create(size=(w, h), colorfmt="rgba")
            self._texture.min_filter = "linear"
            self._texture.mag_filter = "linear"
            self._tex_size = (w, h)
        self._texture.blit_buffer(rgba_bytes, colorfmt="rgba", bufferfmt="ubyte")
        self._redraw()

    def set_error(self):
        self.error_mode = True
        self._texture = None
        self._tex_size = (0, 0)
        self._redraw()

    def _redraw(self, *args):
        self.canvas.before.clear()
        if self.width <= 10 or self.height <= 10:
            return
        with self.canvas.before:
            if DEBUG_HITBOXES:
                Color(0, 0.8, 1, 0.22)
                RoundedRectangle(pos=self.pos, size=self.size, radius=[self.corner_radius])

            if not self.error_mode and self._texture is not None:
                Color(1, 1, 1, 1)
                RoundedRectangle(
                    pos=self.pos,
                    size=self.size,
                    radius=[self.corner_radius],
                    texture=self._texture,
                )


class DynamicSoundChart(FloatLayout):
    """Grafic animat (60 FPS) cu curbă lină pentru nivelul de zgomot citit de pe cameră."""
    error_mode = BooleanProperty(True)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.num_points = 7
        self.targets = []
        self.currents = []
        Clock.schedule_interval(self.animate, 1 / 60.0)
        self.bind(pos=self.update_canvas, size=self.update_canvas, error_mode=self.update_canvas)

    def push_value(self, normalized_level):
        val = max(0.05, min(0.95, float(normalized_level)))
        self.error_mode = False
        if not self.targets:
            self.targets = [val] * self.num_points
            self.currents = [val] * self.num_points
        else:
            self.targets.pop(0)
            self.targets.append(val)
        self.update_canvas()

    def set_error(self):
        self.error_mode = True
        self.targets = []
        self.currents = []
        self.update_canvas()

    def animate(self, dt):
        if self.error_mode or not self.targets:
            return
        needs_update = False
        for i in range(self.num_points):
            diff = self.targets[i] - self.currents[i]
            if abs(diff) > 0.001:
                self.currents[i] += diff * 8 * dt
                needs_update = True
        if needs_update:
            self.update_canvas()

    def _catmull_rom(self, coords, subdivisions=10):
        """Interpolează punctele într-o curbă lină între valorile senzorului."""
        smooth = []
        n = len(coords)
        y_min = self.y + 5
        y_max = self.y + self.height - 5
        for i in range(n - 1):
            p0 = coords[max(i - 1, 0)]
            p1 = coords[i]
            p2 = coords[i + 1]
            p3 = coords[min(i + 2, n - 1)]
            for s in range(subdivisions):
                t = s / float(subdivisions)
                t2 = t * t
                t3 = t2 * t
                x = 0.5 * (
                    (2 * p1[0])
                    + (-p0[0] + p2[0]) * t
                    + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2
                    + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3
                )
                y = 0.5 * (
                    (2 * p1[1])
                    + (-p0[1] + p2[1]) * t
                    + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2
                    + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3
                )
                smooth.extend([x, max(y_min, min(y_max, y))])
        smooth.extend([coords[-1][0], coords[-1][1]])
        return smooth

    def update_canvas(self, *args):
        self.canvas.before.clear()
        if self.width <= 10 or self.height <= 10:
            return
        with self.canvas.before:
            if DEBUG_HITBOXES:
                Color(0, 0.8, 1, 0.2)
                RoundedRectangle(pos=self.pos, size=self.size, radius=[8])

            if self.error_mode or len(self.currents) < 2:
                return

            Color(rgba=get_color_from_hex("#FF821C"))
            pad_x = 6
            step = (self.width - 2 * pad_x) / (self.num_points - 1)
            usable_h = self.height - 12

            coords = [
                (self.x + pad_x + i * step, self.y + 6 + self.currents[i] * usable_h)
                for i in range(self.num_points)
            ]

            Line(points=self._catmull_rom(coords), width=1.8, joint="round", cap="round")
            for x, y in coords:
                Ellipse(pos=(x - 3.5, y - 3.5), size=(7, 7))


class DynamicBatteryChart(FloatLayout):
    """Grafic animat (60 FPS) cu 5 bare rotunjite pentru istoricul nivelului bateriei."""
    error_mode = BooleanProperty(True)

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.num_bars = 5
        self.targets = []
        self.currents = []
        Clock.schedule_interval(self.animate, 1 / 60.0)
        self.bind(pos=self.update_canvas, size=self.update_canvas, error_mode=self.update_canvas)

    def push_value(self, normalized_battery):
        val = max(0.08, min(1.0, float(normalized_battery)))
        self.error_mode = False
        if not self.targets:
            self.targets = [val] * self.num_bars
            self.currents = [val] * self.num_bars
        else:
            self.targets.pop(0)
            self.targets.append(val)
        self.update_canvas()

    def set_error(self):
        self.error_mode = True
        self.targets = []
        self.currents = []
        self.update_canvas()

    def animate(self, dt):
        if self.error_mode or not self.targets:
            return
        needs_update = False
        for i in range(self.num_bars):
            diff = self.targets[i] - self.currents[i]
            if abs(diff) > 0.001:
                self.currents[i] += diff * 6 * dt
                needs_update = True
        if needs_update:
            self.update_canvas()

    def update_canvas(self, *args):
        self.canvas.before.clear()
        if self.width <= 10 or self.height <= 10:
            return
        with self.canvas.before:
            if DEBUG_HITBOXES:
                Color(0, 0.8, 1, 0.2)
                RoundedRectangle(pos=self.pos, size=self.size, radius=[8])

            if self.error_mode or not self.currents:
                return

            gap = 8
            bar_width = (self.width - gap * (self.num_bars - 1)) / self.num_bars
            peak_idx = self.currents.index(max(self.currents))

            for i in range(self.num_bars):
                # Evidențiază cea mai mare bară cu portocaliu mai aprins
                Color(rgba=get_color_from_hex("#FF821C" if i == peak_idx else "#D98236"))
                x = self.x + i * (bar_width + gap)
                bar_h = max(8, self.currents[i] * self.height)
                RoundedRectangle(pos=(x, self.y), size=(bar_width, bar_h), radius=[5, 5, 2, 2])


# ==========================================
# ECRANELE APLICAȚIEI (LOGICA PYTHON)
# ==========================================

class StartScreen(Screen):
    """Ecranul inițial de bun venit (Get Started)."""
    pass


class HomeScreen(Screen):
    """Preia periodic datele de sunet și baterie din coada backend-ului pyserial."""
    battery_text = StringProperty("Error23")
    battery_font_size = NumericProperty(23)
    sound_state_text = StringProperty("Error23")
    noise_status_text = StringProperty("Error23")
    voltage_text = StringProperty("Error23")

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        Clock.schedule_interval(self._poll_backend, 0.25)

    def trigger_fetch(self):
        """Butonul Home din bara de jos forteaza citirea imediata."""
        self._poll_backend(0)

    def _poll_backend(self, dt):
        app = App.get_running_app()
        if app is None or not hasattr(app, "backend"):
            return

        if not app.backend.connected:
            self._apply_error_state()
            return

        # Golim coada pana la cel mai nou pachet SOUND
        latest_data = None
        while True:
            try:
                latest_data = app.backend.sensor_queue.get_nowait()
            except queue.Empty:
                break

        if latest_data is not None:
            self._apply_sensor_data(latest_data)

        # Alerta de plans (citita centralizat de aplicatie) are prioritate fata de nivelul curent
        if app.alert_text:
            self.noise_status_text = app.alert_text

    def _apply_sensor_data(self, data):
        """Actualizează bateria și senzorul de zgomot pe baza datelor primite."""
        voltage = data.get("battery_voltage")
        percent = data.get("battery_percent")

        if percent is None and voltage is not None:
            percent = int(max(0, min(100, round((float(voltage) - 3.0) / 1.2 * 100))))

        if percent is not None:
            pct = max(0, min(100, int(round(float(percent)))))
            self.battery_text = f"{pct}%"
            self.battery_font_size = 33
            self.ids.battery_chart.push_value(pct / 100.0)
        else:
            # Placa nu masoara bateria (inca): afisam N/A, nu o valoare inventata
            self.battery_text = "N/A"
            self.battery_font_size = 23
            self.ids.battery_chart.set_error()

        self.voltage_text = f"Voltage: {float(voltage):.1f}V" if voltage is not None else "Voltage: N/A"

        sound_active = data.get("sound_active")
        sound_level = data.get("sound_level")

        if sound_active is False:
            self.sound_state_text = "Inactive"
            self.noise_status_text = "Off"
            self.ids.sound_chart.set_error()
            return

        if sound_level is not None:
            lvl = max(0.0, min(100.0, float(sound_level)))
            self.sound_state_text = "Active"
            if lvl < 40:
                self.noise_status_text = "OK(Quiet)"
            elif lvl < 70:
                self.noise_status_text = "Moderate"
            else:
                self.noise_status_text = "Loud!"
            app = App.get_running_app()
            if app is not None and app.alert_text:
                self.noise_status_text = app.alert_text
            self.ids.sound_chart.push_value(lvl / 100.0)
        else:
            self.sound_state_text = "Error23"
            self.noise_status_text = "Error23"
            self.ids.sound_chart.set_error()

    def _apply_error_state(self):
        """Afișează Error23 peste tot când camera nu răspunde."""
        self.battery_text = "Error23"
        self.battery_font_size = 23
        self.sound_state_text = "Error23"
        self.noise_status_text = "Error23"
        self.voltage_text = "Error23"
        if "sound_chart" in self.ids:
            self.ids.sound_chart.set_error()
        if "battery_chart" in self.ids:
            self.ids.battery_chart.set_error()


class CameraScreen(Screen):
    """Preia cel mai nou cadru JPEG din backend-ul pyserial și controlează blitz-ul."""
    flash_on = BooleanProperty(False)
    flash_feedback = StringProperty("")

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._clear_feedback_ev = None
        self._poll_ev = None
        self._decoding = False   # un singur cadru decodat odata; cele noi asteapta in backend

    def on_enter(self, *args):
        self.start_stream()

    def on_leave(self, *args):
        self.stop_stream()

    def start_stream(self):
        app = App.get_running_app()
        if app and hasattr(app, "backend"):
            app.backend.set_stream(True)
        if self._poll_ev is None:
            self._poll_ev = Clock.schedule_interval(self._poll_frame, 1 / 30.0)

    def stop_stream(self):
        if self._poll_ev is not None:
            self._poll_ev.cancel()
            self._poll_ev = None
        app = App.get_running_app()
        if app and hasattr(app, "backend"):
            app.backend.set_stream(False)

    def reconnect_stream(self):
        app = App.get_running_app()
        if app and hasattr(app, "backend"):
            app.backend.set_stream(True)

    def _poll_frame(self, dt):
        app = App.get_running_app()
        if app is None or not hasattr(app, "backend"):
            return

        if not app.backend.connected:
            self._set_feed_error()
            self.flash_on = False   # la deconectare placa stinge blitzul: butonul arata la fel
            return

        # Daca inca decodam cadrul anterior, nu luam altul: backend-ul pastreaza mereu doar cel mai nou
        if self._decoding:
            return

        jpg_bytes = app.backend.get_latest_frame()
        if not jpg_bytes:
            return

        feed = self.ids.get("camera_feed")
        if feed is None:
            return
        target_w = max(64, int(feed.width))
        target_h = max(64, int(feed.height))
        self._decoding = True
        threading.Thread(
            target=self._decode_worker, args=(jpg_bytes, target_w, target_h), daemon=True
        ).start()

    def _decode_worker(self, jpg_bytes, target_w, target_h):
        """Decodifică JPEG-ul pe un fir separat, ca interfața să nu se blocheze."""
        try:
            pil_img = PILImage.open(io.BytesIO(jpg_bytes))
            pil_img.draft("RGB", (target_w, target_h))   # decodare JPEG direct la o rezolutie apropiata (mai rapid)
            pil_img = pil_img.convert("RGBA")
            pil_img = ImageOps.fit(pil_img, (target_w, target_h), method=PILImage.Resampling.BILINEAR)
            pil_img = pil_img.transpose(PILImage.FLIP_TOP_BOTTOM)
            raw = pil_img.tobytes()
            Clock.schedule_once(lambda dt: self._push_frame(raw, target_w, target_h))
        except Exception as e:
            print(f"[camera] cadru invalid: {e!r}")
            self._decoding = False

    def _push_frame(self, raw, w, h):
        """Rulează pe firul interfeței: doar copiază pixelii gata pregătiți în textură."""
        self._decoding = False
        if self._poll_ev is None:      # am parasit ecranul intre timp
            return
        feed = self.ids.get("camera_feed")
        if feed is not None:
            feed.update_frame(raw, w, h)

    def _set_feed_error(self):
        feed = self.ids.get("camera_feed")
        if feed is not None:
            feed.set_error()

    def toggle_flash(self):
        """Trimite comanda binară FLASH prin pyserial și așteaptă ACK."""
        target_state = not self.flash_on
        threading.Thread(target=self._flash_worker, args=(target_state,), daemon=True).start()

    def _flash_worker(self, target_state):
        app = App.get_running_app()
        ok = False
        if app and hasattr(app, "backend"):
            ok = app.backend.set_flash(target_state, intensity=220, timeout=1.5)
        Clock.schedule_once(lambda dt: self._apply_flash_result(ok, target_state))

    def _apply_flash_result(self, ok, new_state):
        if ok:
            self.flash_on = new_state
            self.flash_feedback = ""
        else:
            self.flash_on = False
            self.flash_feedback = "Flash: Error23"
            if self._clear_feedback_ev:
                self._clear_feedback_ev.cancel()
            self._clear_feedback_ev = Clock.schedule_once(lambda dt: setattr(self, 'flash_feedback', ''), 2.0)


# ==========================================
# DEFINIȚIA INTERFEȚEI (KV LANGUAGE)
# ==========================================

kv_design = '''
#:import get_color_from_hex kivy.utils.get_color_from_hex
#:import SlideTransition kivy.uix.screenmanager.SlideTransition

# Stil vizual pentru feedback-ul de apăsare și starea activă (ex. lanternă pornită)
<HitButton>:
    canvas.after:
        Color:
            rgba: (0, 1, 0.4, 0.28) if self.debug_mode else ((1, 1, 1, 0.16) if self.state == 'down' else ((1, 0.51, 0.11, 0.22) if self.active else (0, 0, 0, 0)))
        RoundedRectangle:
            pos: self.pos
            size: self.size
            radius: [self.height / 2] if self.is_pill else self.radius_val
        Color:
            rgba: get_color_from_hex("#FF821C") if self.active else (0, 0, 0, 0)
        Line:
            rounded_rectangle: (self.x, self.y, self.width, self.height, self.height / 2 if self.is_pill else self.radius_val[0])
            width: 1.8

# Etichete Error23 afișate automat când senzorii sau camera nu sunt disponibile
<DynamicSoundChart>:
    Label:
        text: "Error23" if root.error_mode else ""
        font_name: "Poppins-SemiBold.ttf"
        font_size: 14
        color: get_color_from_hex("#FF821C")
        pos_hint: {'center_x': 0.5, 'center_y': 0.5}

<DynamicBatteryChart>:
    Label:
        text: "Error23" if root.error_mode else ""
        font_name: "Poppins-SemiBold.ttf"
        font_size: 14
        color: get_color_from_hex("#FF821C")
        pos_hint: {'center_x': 0.5, 'center_y': 0.5}

<CameraFeedWidget>:
    Label:
        text: "Error23" if root.error_mode else ""
        font_name: "Poppins-SemiBold.ttf"
        font_size: 20
        color: get_color_from_hex("#FF821C")
        pos_hint: {'center_x': 0.5, 'center_y': 0.5}

# Managerul ecranelor active
ScreenManager:
    transition: SlideTransition(duration=0.25)
    StartScreen:
    HomeScreen:
    CameraScreen:

# 1. Pagina de start
<StartScreen>:
    name: 'start'
    FloatLayout:
        CrispImage:
            crisp_source: app.start_bg
            fit_mode: 'fill'
            size_hint: 1, 1
            pos_hint: {'x': 0, 'y': 0}

        # Hitbox calibrat exact pe butonul "Get Started" (X=26, Y=760, W=349, H=76)
        HitButton:
            is_pill: True
            size_hint: 0.8682, 0.0870
            pos_hint: {'x': 0.0647, 'y': 0.0435}
            on_release: app.switch_screen('home', is_start=True)

# 2. Pagina Home (status senzori + grafice live)
<HomeScreen>:
    name: 'home'
    FloatLayout:
        canvas.before:
            Color:
                rgba: 0, 0, 0, 1
            Rectangle:
                pos: self.pos
                size: self.size

        CrispImage:
            crisp_source: app.home_bg
            fit_mode: 'fill'
            size_hint: 1, 1
            pos_hint: {'x': 0, 'y': 0}

        # Valori dinamice în cardul principal
        Label:
            text: root.battery_text
            font_name: "Poppins-Bold.ttf"
            font_size: root.battery_font_size
            color: 1, 1, 1, 1
            size_hint: 0.43, None
            height: 44
            pos_hint: {'x': 0.082, 'center_y': 0.742}
            text_size: self.size
            halign: 'left'
            valign: 'middle'

        Label:
            text: root.sound_state_text
            font_name: "Poppins-SemiBold.ttf"
            font_size: 14.5
            color: 1, 1, 1, 1
            size_hint: 0.36, None
            height: 24
            pos_hint: {'x': 0.148, 'center_y': 0.636}
            text_size: self.size
            halign: 'left'
            valign: 'middle'

        Label:
            text: root.noise_status_text
            font_name: "Poppins-SemiBold.ttf"
            font_size: 15.5
            color: 1, 1, 1, 1
            size_hint: 0.43, None
            height: 24
            pos_hint: {'x': 0.082, 'center_y': 0.602}
            text_size: self.size
            halign: 'left'
            valign: 'middle'

        # Card stânga: grafic nivel zgomot
        DynamicSoundChart:
            id: sound_chart
            size_hint: 0.32, 0.072
            pos_hint: {'center_x': 0.243, 'y': 0.292}

        # Card dreapta: tensiune și grafic baterie
        Label:
            text: root.voltage_text
            font_name: "Poppins-SemiBold.ttf"
            font_size: 13
            color: 1, 1, 1, 1
            size_hint: 0.34, None
            height: 22
            pos_hint: {'x': 0.594, 'center_y': 0.382}
            text_size: self.size
            halign: 'left'
            valign: 'middle'

        DynamicBatteryChart:
            id: battery_chart
            size_hint: 0.31, 0.072
            pos_hint: {'center_x': 0.755, 'y': 0.294}

        # Bara de navigare jos (Home = refresh date, Camera = ecran stream)
        HitButton:
            is_pill: True
            size_hint: 0.1866, 0.0858
            pos_hint: {'center_x': 0.138, 'center_y': 0.143}
            on_release: root.trigger_fetch()

        HitButton:
            is_pill: True
            size_hint: 0.1866, 0.0858
            pos_hint: {'center_x': 0.500, 'center_y': 0.143}
            on_release: app.switch_screen('camera')

# 3. Pagina Camera (stream live + buton lanternă)
<CameraScreen>:
    name: 'camera'
    FloatLayout:
        canvas.before:
            Color:
                rgba: 0, 0, 0, 1
            Rectangle:
                pos: self.pos
                size: self.size

        CrispImage:
            crisp_source: app.camera_bg
            fit_mode: 'fill'
            size_hint: 1, 1
            pos_hint: {'x': 0, 'y': 0}

        # Zona de afișare video
        CameraFeedWidget:
            id: camera_feed
            corner_radius: 28
            size_hint: 0.920, 0.440
            pos_hint: {'center_x': 0.500, 'y': 0.348}

        # Mesaj temporar dacă nu răspunde LED-ul flash
        Label:
            text: root.flash_feedback if root.flash_feedback else app.alert_text
            font_name: "Poppins-SemiBold.ttf"
            font_size: 12
            color: get_color_from_hex("#FF821C")
            size_hint: 0.6, None
            height: 20
            pos_hint: {'center_x': 0.500, 'center_y': 0.328}

        # Buton control lanternă
        HitButton:
            is_pill: True
            active: root.flash_on
            size_hint: 0.1866, 0.0858
            pos_hint: {'center_x': 0.500, 'center_y': 0.268}
            on_release: root.toggle_flash()

        # Bara de navigare jos (Home = înapoi, Camera = reconectare stream)
        HitButton:
            is_pill: True
            size_hint: 0.1866, 0.0858
            pos_hint: {'center_x': 0.138, 'center_y': 0.143}
            on_release: app.switch_screen('home')

        HitButton:
            is_pill: True
            size_hint: 0.1866, 0.0858
            pos_hint: {'center_x': 0.500, 'center_y': 0.143}
            on_release: root.reconnect_stream()
'''


# ==========================================
# PUNCTUL DE INTRARE AL APLICAȚIEI
# ==========================================

class ESPCameraApp(App):
    start_bg = StringProperty(START_BG)
    home_bg = StringProperty(HOME_BG)
    camera_bg = StringProperty(CAMERA_BG)
    alert_text = StringProperty("")   # "CRYING!" cat timp alerta e activa, altfel ""

    ALERT_SHOW_SEC = 10.0

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.backend = BabyCamBackend(host=ESP32_HOST, port=ESP32_PORT)

    def build(self):
        self._alert_until = 0.0
        self.backend.start()
        Clock.schedule_interval(self._poll_alerts, 0.25)
        return Builder.load_string(kv_design)

    def _poll_alerts(self, dt):
        """Citește alertele de plâns din backend indiferent de ecranul deschis."""
        try:
            while True:
                self.backend.alert_queue.get_nowait()
                self._alert_until = time.monotonic() + self.ALERT_SHOW_SEC
        except queue.Empty:
            pass
        if not self.backend.connected:
            self._alert_until = 0.0
        self.alert_text = "CRYING!" if time.monotonic() < self._alert_until else ""

    def on_stop(self):
        self.backend.stop()

    def switch_screen(self, screen_name, is_start=False):
        """Schimbă ecranul cu slide din Start și fade discret între Home și Camera."""
        sm = self.root
        if sm.current == screen_name or sm.transition.is_active:
            return
        if is_start:
            sm.transition = SlideTransition(direction='left', duration=0.25)
        else:
            sm.transition = FadeTransition(duration=0.14)
        sm.current = screen_name


if __name__ == '__main__':
    ESPCameraApp().run()