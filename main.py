from kivy.config import Config
# Forțăm rezoluția de telefon mobil și blocăm redimensionarea ferestrei pe PC
Config.set('graphics', 'width', '360')
Config.set('graphics', 'height', '740')
Config.set('graphics', 'resizable', '0')

from kivy.app import App
from kivy.lang import Builder
from kivy.core.window import Window

kv_design = '''
#:import get_color_from_hex kivy.utils.get_color_from_hex

<BoldLabel@Label>:
    font_name: 'Poppins-Bold.ttf'
    color: 1, 1, 1, 1
    text_size: self.size
    halign: 'left'
    valign: 'middle'

<RegularLabel@Label>:
    font_name: 'Poppins-Regular.ttf'
    color: 1, 1, 1, 1
    text_size: self.size
    halign: 'left'
    valign: 'middle'

<GlassCard@FloatLayout>:
    canvas.before:
        Color:
            rgba: get_color_from_hex("#ffffff22")
        RoundedRectangle:
            pos: self.pos
            size: self.size
            radius: [24]
        Color:
            rgba: get_color_from_hex("#ffffff4D")
        Line:
            rounded_rectangle: (self.x, self.y, self.width, self.height, 24)
            width: 1.2

FloatLayout:
    # Fundalul principal exportat din Figma
    Image:
        source: 'iPhone 17 - 1.png'
        fit_mode: "fill"
        size_hint: 1, 1
        pos_hint: {'center_x': 0.5, 'center_y': 0.5}

    # --- HEADER ---
    Image:
        source: 'game-icons_cctv-camera.png'
        size_hint: None, None
        size: "40dp", "40dp"
        pos_hint: {"x": 0.08, "top": 0.96}
        fit_mode: "contain"

    BoldLabel:
        text: "Welcome!"
        color: get_color_from_hex("#F08B3B")
        font_size: "34sp"
        size_hint: 0.8, None
        height: "40dp"
        pos_hint: {"x": 0.08, "top": 0.90}

    # --- CARD PRINCIPAL (ESP32-CAM) ---
    GlassCard:
        size_hint: 0.84, 0.28
        pos_hint: {"center_x": 0.5, "top": 0.83}

        # Bulina Live (Mutată deasupra widget-urilor copil pentru a evita eroarea)
        canvas:
            Color:
                rgba: 1, 0, 0, 1
            Ellipse:
                pos: self.width * 0.62 + self.x, self.height * 0.82 + self.y
                size: dp(10), dp(10)

        # Date stânga
        BoldLabel:
            text: "ESP32 - CAM 01"
            font_size: "16sp"
            size_hint: 0.5, None
            height: "20dp"
            pos_hint: {"x": 0.08, "top": 0.92}
            
        BoldLabel:
            text: "67%"
            font_size: "32sp"
            size_hint: 0.5, None
            height: "40dp"
            pos_hint: {"x": 0.08, "top": 0.80}

        Image:
            source: 'basil_battery-most-outline.png'
            size_hint: None, None
            size: "16dp", "16dp"
            pos_hint: {"x": 0.08, "top": 0.63}
            
        RegularLabel:
            text: "Battery 18650"
            font_size: "11sp"
            size_hint: 0.4, None
            height: "16dp"
            pos_hint: {"x": 0.15, "top": 0.63}

        BoldLabel:
            text: "Sound sensor"
            font_size: "16sp"
            size_hint: 0.5, None
            height: "20dp"
            pos_hint: {"x": 0.08, "top": 0.45}

        Image:
            source: 'akar-icons_sound-on.png'
            size_hint: None, None
            size: "16dp", "16dp"
            pos_hint: {"x": 0.08, "top": 0.32}
            
        RegularLabel:
            text: "Active"
            font_size: "11sp"
            size_hint: 0.4, None
            height: "16dp"
            pos_hint: {"x": 0.15, "top": 0.32}

        RegularLabel:
            text: "OK(Quiet)"
            font_size: "11sp"
            size_hint: 0.5, None
            height: "16dp"
            pos_hint: {"x": 0.08, "top": 0.20}
                
        BoldLabel:
            text: "Live"
            font_size: "16sp"
            size_hint: None, None
            size: "40dp", "20dp"
            pos_hint: {"x": 0.67, "top": 0.92}

        # Imaginea camerei
        Image:
            source: 'image 1.png'
            size_hint: 0.45, 0.65
            pos_hint: {"right": 0.95, "y": 0.05}
            fit_mode: "contain"

    # --- TITLU FEATURES ---
    BoldLabel:
        text: "Features"
        color: get_color_from_hex("#F08B3B")
        font_size: "28sp"
        size_hint: 0.8, None
        height: "40dp"
        pos_hint: {"x": 0.08, "top": 0.52}

    # --- CARDURI MINI ---
    # Card Zgomot
    GlassCard:
        size_hint: 0.4, 0.22
        pos_hint: {"x": 0.08, "top": 0.45}
        
        Image:
            source: 'reicon_sound.png'
            size_hint: None, None
            size: "20dp", "20dp"
            pos_hint: {"x": 0.1, "top": 0.9}
            
        BoldLabel:
            text: "Sound sensor"
            font_size: "11sp"
            size_hint: 0.7, None
            height: "20dp"
            pos_hint: {"x": 0.28, "top": 0.9}
            
        RegularLabel:
            text: "Noise level"
            font_size: "10sp"
            size_hint: 0.8, None
            height: "15dp"
            pos_hint: {"x": 0.1, "top": 0.72}
            
        # Grafic desenat automat
        Widget:
            size_hint: 1, 0.4
            pos_hint: {"x": 0, "y": 0}
            canvas:
                Color:
                    rgba: get_color_from_hex("#F08B3B")
                Line:
                    points: [self.x+10, self.y+20, self.x+30, self.y+40, self.x+50, self.y+25, self.x+70, self.y+55, self.x+90, self.y+35, self.x+110, self.y+15]
                    width: 1.5
                Ellipse:
                    pos: self.x+7, self.y+17
                    size: 6, 6
                Ellipse:
                    pos: self.x+27, self.y+37
                    size: 6, 6
                Ellipse:
                    pos: self.x+47, self.y+22
                    size: 6, 6
                Ellipse:
                    pos: self.x+67, self.y+52
                    size: 6, 6
                Ellipse:
                    pos: self.x+87, self.y+32
                    size: 6, 6
                Ellipse:
                    pos: self.x+107, self.y+12
                    size: 6, 6

    # Card Baterie
    GlassCard:
        size_hint: 0.4, 0.22
        pos_hint: {"right": 0.92, "top": 0.45}
        
        Image:
            source: 'energy-icons_battery-9v-20-bold.png'
            size_hint: None, None
            size: "20dp", "20dp"
            pos_hint: {"x": 0.1, "top": 0.9}
            
        BoldLabel:
            text: "Battery 18650"
            font_size: "11sp"
            size_hint: 0.7, None
            height: "20dp"
            pos_hint: {"x": 0.28, "top": 0.9}
            
        RegularLabel:
            text: "Voltage: 3.7V"
            font_size: "10sp"
            size_hint: 0.8, None
            height: "15dp"
            pos_hint: {"x": 0.1, "top": 0.72}
            
        # Bare desenate automat
        Widget:
            size_hint: 1, 0.4
            pos_hint: {"x": 0, "y": 0}
            canvas:
                Color:
                    rgba: get_color_from_hex("#F08B3B")
                Rectangle:
                    pos: self.x+15, self.y+15
                    size: 12, 25
                Rectangle:
                    pos: self.x+35, self.y+15
                    size: 12, 35
                Rectangle:
                    pos: self.x+55, self.y+15
                    size: 12, 55
                Rectangle:
                    pos: self.x+75, self.y+15
                    size: 12, 20
                Rectangle:
                    pos: self.x+95, self.y+15
                    size: 12, 30

    # --- BARA DE NAVIGARE JOS ---
    BoxLayout:
        orientation: 'horizontal'
        size_hint: 0.84, 0.1
        pos_hint: {"center_x": 0.5, "y": 0.05}
        spacing: "30dp"
        
        Button:
            background_normal: 'bxs_home.png'
            background_down: 'bxs_home.png'
            size_hint: None, None
            size: "65dp", "65dp"
            pos_hint: {"center_y": 0.5}
            
        Button:
            background_normal: 'cbi_smart-camera.png'
            background_down: 'cbi_smart-camera.png'
            size_hint: None, None
            size: "65dp", "65dp"
            pos_hint: {"center_y": 0.5}
            
        Button:
            background_normal: 'clarity_settings-solid.png'
            background_down: 'clarity_settings-solid.png'
            size_hint: None, None
            size: "65dp", "65dp"
            pos_hint: {"center_y": 0.5}
'''

class ESPCameraApp(App):
    def build(self):
        return Builder.load_string(kv_design)

if __name__ == '__main__':
    ESPCameraApp().run()