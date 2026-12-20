import cv2
import mediapipe as mp
import numpy as np
import pyautogui
import json
import os
import sys
import time
import urllib.request
import threading
import subprocess
import webbrowser
import winreg
from queue import Queue
from pathlib import Path
from tkinter import Tk, Toplevel, Button, Label, Frame, StringVar, DoubleVar, IntVar, LabelFrame, messagebox, Menu, Checkbutton, Scale, HORIZONTAL, OptionMenu, Entry
from sklearn.neighbors import KNeighborsClassifier
import joblib
from mediapipe.tasks import python as mp_tasks
from mediapipe.tasks.python import vision as mp_vision
import pystray
from PIL import Image, ImageDraw

# ============================================================
#  НАСТРОЙКИ
# ============================================================
pyautogui.PAUSE = 0.05
pyautogui.FAILSAFE = True

CAMERA_WIDTH  = 320
CAMERA_HEIGHT = 240
FRAME_SKIP    = 2

APP_NAME = "HandAI"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

# === ССЫЛКА НА BOOSTY (замени на свою) ===
BOOSTY_URL = "https://boosty.to/gabgagachka"

def get_app_data_dir():
    app_data = Path(os.environ.get('APPDATA', '')) / 'HandAI'
    app_data.mkdir(parents=True, exist_ok=True)
    return app_data

APP_DATA_DIR = get_app_data_dir()
DATASET_FILE  = str(APP_DATA_DIR / "gesture_dataset.json")
MODEL_FILE    = str(APP_DATA_DIR / "gesture_model.pkl")
TASK_MODEL    = str(APP_DATA_DIR / "hand_landmarker.task")
CONFIG_FILE   = str(APP_DATA_DIR / "config.json")

TASK_MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/"
    "hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task"
)

HAND_CONNECTIONS = [
    (0,1),(1,2),(2,3),(3,4),
    (0,5),(5,6),(6,7),(7,8),
    (0,9),(9,10),(10,11),(11,12),
    (0,13),(13,14),(14,15),(15,16),
    (0,17),(17,18),(18,19),(19,20),
    (5,9),(9,13),(13,17),
]

# ============================================================
#  ПОИСК УСТАНОВЛЕННЫХ БРАУЗЕРОВ
# ============================================================
def find_installed_browsers():
    """Ищет установленные браузеры в системе."""
    browsers = {}
    
    # Стандартные пути установки
    common_paths = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files\Mozilla Firefox\firefox.exe",
        r"C:\Program Files (x86)\Mozilla Firefox\firefox.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Opera Software\Opera Stable\opera.exe",
        r"C:\Program Files\Yandex\YandexBrowser\Application\browser.exe",
        r"C:\Users\{}\AppData\Local\Yandex\YandexBrowser\Application\browser.exe".format(os.getlogin()),
    ]
    
    # Проверяем реестр для браузеров
    registry_paths = [
        r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\chrome.exe",
        r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\firefox.exe",
        r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\msedge.exe",
        r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\opera.exe",
    ]
    
    # Из реестра
    for reg_path in registry_paths:
        try:
            key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, reg_path)
            path, _ = winreg.QueryValueEx(key, "")
            winreg.CloseKey(key)
            if os.path.exists(path):
                name = Path(path).stem
                browsers[name] = path
        except Exception:
            try:
                key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_path)
                path, _ = winreg.QueryValueEx(key, "")
                winreg.CloseKey(key)
                if os.path.exists(path):
                    name = Path(path).stem
                    browsers[name] = path
            except Exception:
                pass
    
    # Из стандартных путей
    for path in common_paths:
        if os.path.exists(path):
            name = Path(path).stem
            browsers[name] = path
    
    # Если ничего не нашли — добавляем системный браузер по умолчанию
    if not browsers:
        try:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, 
                r"SOFTWARE\Microsoft\Windows\Shell\Associations\UrlAssociations\http\UserChoice")
            prog_id, _ = winreg.QueryValueEx(key, "ProgId")
            winreg.CloseKey(key)
            
            key2 = winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, 
                f"{prog_id}\\shell\\open\\command")
            cmd, _ = winreg.QueryValueEx(key2, "")
            winreg.CloseKey(key2)
            
            # Извлекаем путь из команды (обычно "C:\path\browser.exe" "%1")
            browser_path = cmd.split('"')[1] if '"' in cmd else cmd.split()[0]
            if os.path.exists(browser_path):
                browsers["Системный браузер"] = browser_path
        except Exception:
            pass
    
    return browsers

# ============================================================
#  ЖЕСТЫ (с динамическими действиями)
# ============================================================
def get_browser_action():
    """Возвращает действие для открытия браузера."""
    def action():
        config = load_config()
        browser_path = config.get("selected_browser_path", "")
        if browser_path and os.path.exists(browser_path):
            subprocess.Popen([browser_path])
        else:
            # Fallback: открыть через системный браузер
            webbrowser.open("https://www.google.com")
    return action

def get_site_action():
    """Возвращает действие для открытия сайта."""
    def action():
        config = load_config()
        url = config.get("custom_site_url", "https://www.google.com")
        browser_path = config.get("selected_browser_path", "")
        if browser_path and os.path.exists(browser_path):
            subprocess.Popen([browser_path, url])
        else:
            webbrowser.open(url)
    return action

GESTURES = {
    "empty":         {"action": lambda: None, "label": "✊ Кулак (пусто)", "cooldown": 0.5, "one_shot": False, "hold_time": 0.0},
    "scroll_down":   {"action": lambda: pyautogui.scroll(-5), "label": "⬇ Скролл вниз", "cooldown": 0.8, "one_shot": False, "hold_time": 0.0},
    "scroll_up":     {"action": lambda: pyautogui.scroll(5),  "label": "⬆ Скролл вверх", "cooldown": 0.8, "one_shot": False, "hold_time": 0.0},
    "arrow_left":    {"action": lambda: pyautogui.press('left'), "label": "⬅ Влево", "cooldown": 0.5, "one_shot": False, "hold_time": 0.0},
    "arrow_right":   {"action": lambda: pyautogui.press('right'), "label": "➡ Вправо", "cooldown": 0.5, "one_shot": False, "hold_time": 0.0},
    "confirm":       {"action": lambda: pyautogui.press('enter'), "label": "✓ Подтвердить", "cooldown": 0.8, "one_shot": False, "hold_time": 0.0},
    "open_browser":  {"action": get_browser_action(), "label": "🌐 Открыть браузер", "cooldown": 3.0, "one_shot": True, "hold_time": 1.0},
    "open_site":     {"action": get_site_action(), "label": "🔗 Открыть сайт", "cooldown": 3.0, "one_shot": True, "hold_time": 1.0},
    "close_browser": {"action": lambda: subprocess.Popen(['taskkill', '/IM', 'firefox.exe', '/F']), "label": "❌ Закрыть браузер", "cooldown": 3.0, "one_shot": True, "hold_time": 1.0},
    "mouse_grab":    {"action": None, "label": "✊ Зажать мышь", "cooldown": 0.3, "one_shot": True, "hold_time": 0.0},
    "mouse_release": {"action": None, "label": "🖐 Отпустить мышь", "cooldown": 0.3, "one_shot": True, "hold_time": 0.0},
    "mouse_move":    {"action": None, "label": "🖱️ Двигать мышь", "cooldown": 0.1, "one_shot": False, "hold_time": 0.0},
    "mouse_click":   {"action": None, "label": "🖱️ Клик ЛКМ", "cooldown": 0.4, "one_shot": True, "hold_time": 0.3},
    "num_1":         {"action": lambda: pyautogui.press('1'), "label": "1️⃣ Цифра 1", "cooldown": 0.5, "one_shot": False, "hold_time": 0.0},
    "num_2":         {"action": lambda: pyautogui.press('2'), "label": "2️⃣ Цифра 2", "cooldown": 0.5, "one_shot": False, "hold_time": 0.0},
    "num_3":         {"action": lambda: pyautogui.press('3'), "label": "3️⃣ Цифра 3", "cooldown": 0.5, "one_shot": False, "hold_time": 0.0},
    "num_4":         {"action": lambda: pyautogui.press('4'), "label": "4️⃣ Цифра 4", "cooldown": 0.5, "one_shot": False, "hold_time": 0.0},
    "num_5":         {"action": lambda: pyautogui.press('5'), "label": "5️⃣ Цифра 5", "cooldown": 0.5, "one_shot": False, "hold_time": 0.0},
}

COMBINATIONS = {
    ("num_1", "num_2"):          {"action": lambda: pyautogui.hotkey('ctrl', 's'), "label": "💾 Сохранить", "cooldown": 1.0},
    ("num_1", "num_3"):          {"action": lambda: pyautogui.hotkey('ctrl', 'z'), "label": "↩️ Отменить", "cooldown": 1.0},
    ("scroll_up", "scroll_down"):{"action": lambda: pyautogui.hotkey('ctrl', 'f'), "label": "🔍 Поиск", "cooldown": 1.0},
}

DEFAULT_CONFIG = {
    "gesture_hold_time": 1.0,
    "mouse_sensitivity": 8.0,
    "smoothing_factor": 0.3,
    "scroll_speed": 5,
    "camera_backend": "AUTO",
    "camera_index": 0,
    "stability_threshold": 3,
    "distance_threshold": 0.5,
    "confidence_threshold": 0.85,
    "model_cache_frames": 5,
    "selected_browser_path": "",
    "custom_site_url": "https://www.google.com",
}

CAMERA_BACKENDS = [
    ("DSHOW", cv2.CAP_DSHOW),
    ("MSMF", cv2.CAP_MSMF),
    ("ANY", cv2.CAP_ANY),
]

# ============================================================
#  УТИЛИТЫ
# ============================================================
def load_config():
    if os.path.exists(CONFIG_FILE):
        try:
            with open(CONFIG_FILE, 'r') as f:
                config = json.load(f)
            for key, value in DEFAULT_CONFIG.items():
                if key not in config:
                    config[key] = value
            return config
        except Exception:
            pass
    return DEFAULT_CONFIG.copy()

def save_config(config):
    try:
        with open(CONFIG_FILE, 'w') as f:
            json.dump(config, f, indent=2)
    except Exception:
        pass

def get_executable_path():
    if getattr(sys, 'frozen', False):
        return sys.executable
    else:
        return f'"{sys.executable}" "{os.path.abspath(__file__)}"'

def is_autostart_enabled():
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ)
        try:
            winreg.QueryValueEx(key, APP_NAME)
            return True
        except FileNotFoundError:
            return False
        finally:
            winreg.CloseKey(key)
    except Exception:
        return False

def enable_autostart():
    try:
        command = f'{get_executable_path()} --minimized'
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE)
        winreg.SetValueEx(key, APP_NAME, 0, winreg.REG_SZ, command)
        winreg.CloseKey(key)
        return True
    except Exception:
        return False

def disable_autostart():
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE)
        winreg.DeleteValue(key, APP_NAME)
        winreg.CloseKey(key)
        return True
    except Exception:
        return False

def is_frame_black(frame, threshold=10):
    if frame is None:
        return True
    return np.mean(frame) < threshold

def _test_backend(index, api, width, height):
    cap = cv2.VideoCapture(index, api)
    if not cap.isOpened():
        cap.release()
        return None
    cap.set(cv2.CAP_PROP_FRAME_WIDTH, width)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, height)
    cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
    valid = 0
    for _ in range(10):
        ret, frame = cap.read()
        if not ret:
            break
        if not is_frame_black(frame):
            valid += 1
    if valid >= 3:
        return cap
    cap.release()
    return None

def open_camera_with_fallback(index=0, preferred_backend="AUTO", width=320, height=240):
    if preferred_backend == "AUTO":
        order = CAMERA_BACKENDS
    else:
        order = [b for b in CAMERA_BACKENDS if b[0] == preferred_backend] + \
                [b for b in CAMERA_BACKENDS if b[0] != preferred_backend]
    for name, api in order:
        cap = _test_backend(index, api, width, height)
        if cap is not None:
            return cap, name
    return None, None

def switch_camera_backend(current_name, index=0, width=320, height=240):
    for name, api in CAMERA_BACKENDS:
        if name == current_name:
            continue
        cap = _test_backend(index, api, width, height)
        if cap is not None:
            return cap, name
    return None, None

# ============================================================
#  MEDIAPIPE
# ============================================================
def ensure_model_file():
    if not os.path.exists(TASK_MODEL):
        urllib.request.urlretrieve(TASK_MODEL_URL, TASK_MODEL)

def create_landmarker():
    ensure_model_file()
    base_options = mp_tasks.BaseOptions(model_asset_path=TASK_MODEL)
    options = mp_vision.HandLandmarkerOptions(
        base_options=base_options,
        running_mode=mp_vision.RunningMode.VIDEO,
        num_hands=2,
        min_hand_detection_confidence=0.7,
        min_hand_presence_confidence=0.5,
        min_tracking_confidence=0.5,
    )
    return mp_vision.HandLandmarker.create_from_options(options)

def detect_hands(landmarker, image, timestamp_ms):
    rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
    mp_img = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
    return landmarker.detect_for_video(mp_img, timestamp_ms)

def draw_landmarks_on_frame(image, hand_landmarks):
    try:
        h, w = image.shape[:2]
        pts = []
        for lm in hand_landmarks:
            x = int(min(max(lm.x, 0.0), 1.0) * w)
            y = int(min(max(lm.y, 0.0), 1.0) * h)
            pts.append((x, y))
        for a, b in HAND_CONNECTIONS:
            cv2.line(image, pts[a], pts[b], (0, 255, 0), 1)
        for (x, y) in pts:
            cv2.circle(image, (x, y), 2, (0, 0, 255), -1)
    except Exception:
        pass

def normalize_landmarks(landmarks):
    try:
        wrist = np.array([landmarks[0].x, landmarks[0].y, landmarks[0].z])
        pts = np.array([[lm.x, lm.y, lm.z] for lm in landmarks])
        diff = pts - wrist
        return diff.flatten().tolist()
    except Exception:
        wrist = landmarks[0]
        norm = []
        for lm in landmarks:
            norm.append(lm.x - wrist.x)
            norm.append(lm.y - wrist.y)
            norm.append(lm.z - wrist.z)
        return norm

def get_palm_center(landmarks):
    indices = [0, 5, 9, 13, 17]
    palm_x = sum(landmarks[i].x for i in indices) / 5
    palm_y = sum(landmarks[i].y for i in indices) / 5
    return palm_x, palm_y

# ============================================================
#  GUI КЛАСС
# ============================================================
class HandAIGUI:
    def __init__(self):
        self.root = Tk()
        self.root.title("🖐 Hand AI Control System")
        self.root.geometry("900x700")
        self.root.configure(bg='#2b2b2b')
        
        self.config = load_config()
        
        self.dataset = {}
        if os.path.exists(DATASET_FILE):
            with open(DATASET_FILE, 'r') as f:
                self.dataset = json.load(f)
        
        self.landmarker = None
        self.cap = None
        self.running = False
        self.last_hand_data = None
        self.current_backend = "—"
        
        self.status_var = StringVar(value="Готов к работе")
        
        self.model = None
        if os.path.exists(MODEL_FILE):
            try:
                self.model = joblib.load(MODEL_FILE)
            except Exception:
                pass
        
        self.mouse_grabbed = False
        self.last_hand_pos = None
        self.free_mouse_active = False
        self.free_mouse_last_pos = None
        self.mouse_sensitivity = self.config.get("mouse_sensitivity", 8.0)
        self.smoothing_factor = self.config.get("smoothing_factor", 0.3)
        self.scroll_speed = self.config.get("scroll_speed", 5)
        
        self.recognition_enabled = True
        self.disabled_gestures = set()
        
        self.prediction_history = []
        self.prediction_history_max = 5
        self.stability_threshold = self.config.get("stability_threshold", 3)
        self.distance_threshold = self.config.get("distance_threshold", 0.5)
        self.confidence_threshold = self.config.get("confidence_threshold", 0.85)
        
        self.gesture_hold_start = {}
        self.gesture_hold_time = self.config.get("gesture_hold_time", 1.0)
        
        self.left_hand_gesture = None
        self.right_hand_gesture = None
        self.combination_cooldown = 0.0
        
        self.model_cache_frames = self.config.get("model_cache_frames", 5)
        self._cache = None
        self._cache_prediction = None
        self._cache_counter = 0
        
        self.last_action_time = 0.0
        self.last_prediction = None
        
        self.debug_window = None
        self.debug_queue = Queue()
        self.debug_vars = {
            "model_status": StringVar(value="❌ модель не загружена"),
            "pause_status": StringVar(value="✅ распознавание работает"),
            "backend_status": StringVar(value="— не запущен"),
            "hands_count": StringVar(value="0"),
            "hand1_pred": StringVar(value="—"), "hand1_conf": StringVar(value="—"),
            "hand1_dist": StringVar(value="—"), "hand1_stable": StringVar(value="—"),
            "hand1_side": StringVar(value="—"),
            "hand2_pred": StringVar(value="—"), "hand2_conf": StringVar(value="—"),
            "hand2_dist": StringVar(value="—"), "hand2_stable": StringVar(value="—"),
            "hand2_side": StringVar(value="—"),
            "combo": StringVar(value="—"),
            "hold": StringVar(value="—"), "mouse": StringVar(value="—"),
            "last_action": StringVar(value="—"),
        }
        
        self.setup_ui()
        self.create_tray_icon()
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)
        
        if '--minimized' in sys.argv:
            self.root.after(500, self.hide_to_tray)
    
    def setup_ui(self):
        Label(self.root, text="🖐 Hand AI Control System",
              font=("Arial", 20, "bold"), bg='#2b2b2b', fg='#00ff88').pack(pady=10)
        
        status_frame = Frame(self.root, bg='#2b2b2b')
        status_frame.pack(pady=5)
        Label(status_frame, text="Статус:", font=("Arial", 12),
              bg='#2b2b2b', fg='white').pack(side='left', padx=5)
        Label(status_frame, textvariable=self.status_var, font=("Arial", 12),
              bg='#2b2b2b', fg='#00ff88').pack(side='left')
        
        control_frame = Frame(self.root, bg='#2b2b2b')
        control_frame.pack(pady=10)
        Button(control_frame, text="▶ Запустить камеру", command=self.start_camera,
               font=("Arial", 12, "bold"), bg='#00aa44', fg='white',
               width=20, height=2).pack(side='left', padx=5)
        Button(control_frame, text="⏹ Остановить", command=self.stop_camera,
               font=("Arial", 12, "bold"), bg='#aa4400', fg='white',
               width=20, height=2).pack(side='left', padx=5)
        Button(control_frame, text="🧠 Обучить модель", command=self.train_model,
               font=("Arial", 12, "bold"), bg='#4444aa', fg='white',
               width=20, height=2).pack(side='left', padx=5)
        Button(control_frame, text="🗑 Сбросить обучение", command=self.reset_training,
               font=("Arial", 12, "bold"), bg='#aa0000', fg='white',
               width=20, height=2).pack(side='left', padx=5)
        self.pause_btn = Button(control_frame, text="⏸ Пауза: ВКЛ",
               command=self.toggle_recognition, font=("Arial", 12, "bold"),
               bg='#00aa44', fg='white', width=20, height=2)
        self.pause_btn.pack(side='left', padx=5)
        
        self.autostart_var = StringVar()
        Checkbutton(control_frame, text="🚀 Автозапуск", variable=self.autostart_var,
                    command=self.toggle_autostart, font=("Arial", 11),
                    bg='#2b2b2b', fg='white', selectcolor='#2b2b2b',
                    activebackground='#2b2b2b', activeforeground='#00ff88').pack(side='left', padx=10)
        self.autostart_var.set("on" if is_autostart_enabled() else "off")
        
        control_frame2 = Frame(self.root, bg='#2b2b2b')
        control_frame2.pack(pady=5)
        Button(control_frame2, text="⚙️ Настройки", command=self.open_settings,
               font=("Arial", 12, "bold"), bg='#888800', fg='white',
               width=20, height=2).pack(side='left', padx=5)
        Button(control_frame2, text="🌐 Браузеры", command=self.open_browser_config,
               font=("Arial", 12, "bold"), bg='#0066cc', fg='white',
               width=20, height=2).pack(side='left', padx=5)
        Button(control_frame2, text="🐛 Отладка", command=self.open_debug_panel,
               font=("Arial", 12, "bold"), bg='#0088aa', fg='white',
               width=20, height=2).pack(side='left', padx=5)
        
        gestures_frame = Frame(self.root, bg='#2b2b2b')
        gestures_frame.pack(pady=10, padx=20, fill='x')
        Label(gestures_frame, text="💾 Сохранить текущий жест (ПКМ — меню):",
              font=("Arial", 14, "bold"), bg='#2b2b2b', fg='#ffaa00').pack(pady=5)
        self.buttons_frame = Frame(gestures_frame, bg='#2b2b2b')
        self.buttons_frame.pack()
        self._build_gesture_buttons()
        
        Label(self.root, text="ℹ️  Вся информация — в окне '🐛 Отладка'.\n"
                              "Камера: 320×240 (оптимально для MediaPipe).\n"
                              "📷 Если DSHOW даёт чёрный экран — авто-переключение.",
              font=("Arial", 10), bg='#2b2b2b', fg='#aaaaaa', justify='left').pack(pady=10)
        
        # === КНОПКА BOOSTY (слева снизу) ===
        boosty_frame = Frame(self.root, bg='#2b2b2b')
        boosty_frame.pack(side='bottom', anchor='w', padx=10, pady=10)
        Button(boosty_frame, text="💛 Поддержать на Boosty",
               command=lambda: webbrowser.open(BOOSTY_URL),
               font=("Arial", 11, "bold"), bg='#f15f2c', fg='white',
               width=22, height=2, cursor='hand2').pack()
    
    def open_browser_config(self):
        """Открывает окно настройки браузеров и сайтов."""
        win = Toplevel(self.root)
        win.title("🌐 Настройка браузеров и сайтов")
        win.geometry("500x400")
        win.configure(bg='#2b2b2b')
        win.transient(self.root)
        win.grab_set()
        
        Label(win, text="🌐 Выбор браузера", font=("Arial", 14, "bold"),
              bg='#2b2b2b', fg='#00ff88').pack(pady=10)
        
        # Поиск браузеров
        browsers = find_installed_browsers()
        browser_names = list(browsers.keys())
        
        if not browser_names:
            Label(win, text="⚠ Браузеры не найдены. Укажите путь вручную.",
                  font=("Arial", 11), bg='#2b2b2b', fg='#ff6600').pack(pady=5)
        
        current_browser = self.config.get("selected_browser_path", "")
        current_browser_name = "Не выбран"
        for name, path in browsers.items():
            if path == current_browser:
                current_browser_name = name
                break
        
        browser_var = StringVar(value=current_browser_name)
        
        if browser_names:
            f1 = Frame(win, bg='#2b2b2b')
            f1.pack(pady=5)
            Label(f1, text="Браузер:", font=("Arial", 11), bg='#2b2b2b', fg='white').pack(side='left', padx=5)
            OptionMenu(f1, browser_var, *browser_names).pack(side='left')
        
        # Ручной ввод пути
        f2 = Frame(win, bg='#2b2b2b')
        f2.pack(pady=5)
        Label(f2, text="Или путь к .exe:", font=("Arial", 11), bg='#2b2b2b', fg='white').pack(side='left', padx=5)
        path_var = StringVar(value=current_browser)
        Entry(f2, textvariable=path_var, font=("Arial", 10), width=40,
              bg='#3b3b3b', fg='white').pack(side='left', padx=5)
        
        Label(win, text="🔗 URL сайта", font=("Arial", 14, "bold"),
              bg='#2b2b2b', fg='#00ff88').pack(pady=10)
        
        current_url = self.config.get("custom_site_url", "https://www.google.com")
        url_var = StringVar(value=current_url)
        
        f3 = Frame(win, bg='#2b2b2b')
        f3.pack(pady=5)
        Label(f3, text="URL:", font=("Arial", 11), bg='#2b2b2b', fg='white').pack(side='left', padx=5)
        Entry(f3, textvariable=url_var, font=("Arial", 10), width=40,
              bg='#3b3b3b', fg='white').pack(side='left', padx=5)
        
        def save_browser_config():
            selected_name = browser_var.get()
            selected_path = path_var.get()
            
            # Если выбран из списка — используем путь из списка
            if selected_name in browsers:
                selected_path = browsers[selected_name]
            
            self.config["selected_browser_path"] = selected_path
            self.config["custom_site_url"] = url_var.get()
            save_config(self.config)
            
            # Обновляем действия жестов
            GESTURES["open_browser"]["action"] = get_browser_action()
            GESTURES["open_site"]["action"] = get_site_action()
            
            self.status_var.set("✓ Настройки браузера сохранены")
            self.root.after(2000, lambda: self.status_var.set("Готов к работе"))
            win.destroy()
        
        Button(win, text="💾 Сохранить", command=save_browser_config, font=("Arial", 12, "bold"),
               bg='#00aa44', fg='white', width=15, height=2).pack(pady=15)
        Button(win, text="❌ Отмена", command=win.destroy, font=("Arial", 12, "bold"),
               bg='#aa4400', fg='white', width=15, height=2).pack(pady=5)
    
    def _build_gesture_buttons(self):
        for w in self.buttons_frame.winfo_children():
            w.destroy()
        row, col = 0, 0
        for key, info in GESTURES.items():
            count = len(self.dataset.get(key, []))
            color = '#333333' if key in self.disabled_gestures else '#555555'
            btn = Button(self.buttons_frame, text=f"{info['label']}\n({count})",
                         command=lambda g=key: self.save_gesture(g),
                         font=("Arial", 9), bg=color, fg='white',
                         width=16, height=2)
            btn.grid(row=row, column=col, padx=3, pady=3)
            btn.bind('<Button-3>', lambda e, g=key: self.create_context_menu(e, g))
            col += 1
            if col >= 5:
                col, row = 0, row + 1
    
    def open_settings(self):
        win = Toplevel(self.root)
        win.title("⚙️ Настройки HandAI")
        win.geometry("520x480")
        win.configure(bg='#2b2b2b')
        win.transient(self.root)
        win.grab_set()
        
        def add_slider(parent, label, var, frm, to, res):
            f = Frame(parent, bg='#2b2b2b')
            f.pack(pady=4)
            Label(f, text=label, font=("Arial", 11), bg='#2b2b2b', fg='white').pack(side='left', padx=5)
            Scale(f, from_=frm, to=to, resolution=res, orient=HORIZONTAL,
                  variable=var, bg='#2b2b2b', fg='white', length=200, showvalue=0).pack(side='left')
            Label(f, textvariable=var, font=("Arial", 11), bg='#2b2b2b', fg='#00aaff').pack(side='left', padx=5)
        
        Label(win, text="Настройки", font=("Arial", 14, "bold"),
              bg='#2b2b2b', fg='#00ff88').pack(pady=8)
        
        hold_var = DoubleVar(value=self.gesture_hold_time)
        scroll_var = IntVar(value=self.scroll_speed)
        cache_var = IntVar(value=self.model_cache_frames)
        backend_var = StringVar(value=self.config.get("camera_backend", "AUTO"))
        index_var = IntVar(value=self.config.get("camera_index", 0))
        
        add_slider(win, "Время удержания жеста (сек):", hold_var, 0.0, 2.0, 0.1)
        add_slider(win, "Скорость скролла:", scroll_var, 1, 20, 1)
        add_slider(win, "Кэш модели (кадров):", cache_var, 1, 10, 1)
        
        Label(win, text="Настройки камеры", font=("Arial", 14, "bold"),
              bg='#2b2b2b', fg='#00ff88').pack(pady=10)
        
        f6 = Frame(win, bg='#2b2b2b')
        f6.pack(pady=4)
        Label(f6, text="Бэкенд камеры:", font=("Arial", 11), bg='#2b2b2b', fg='white').pack(side='left', padx=5)
        OptionMenu(f6, backend_var, "AUTO", "DSHOW", "MSMF", "ANY").pack(side='left')
        
        add_slider(win, "Индекс камеры:", index_var, 0, 5, 1)
        
        def save():
            self.gesture_hold_time = hold_var.get()
            self.scroll_speed = scroll_var.get()
            self.model_cache_frames = cache_var.get()
            self.config["gesture_hold_time"] = self.gesture_hold_time
            self.config["scroll_speed"] = self.scroll_speed
            self.config["model_cache_frames"] = self.model_cache_frames
            self.config["camera_backend"] = backend_var.get()
            self.config["camera_index"] = index_var.get()
            save_config(self.config)
            self.status_var.set("✓ Настройки сохранены")
            self.root.after(2000, lambda: self.status_var.set("Готов к работе"))
            win.destroy()
        
        Button(win, text="💾 Сохранить", command=save, font=("Arial", 12, "bold"),
               bg='#00aa44', fg='white', width=15, height=2).pack(pady=15)
        Button(win, text="❌ Отмена", command=win.destroy, font=("Arial", 12, "bold"),
               bg='#aa4400', fg='white', width=15, height=2).pack(pady=5)
    
    def open_debug_panel(self):
        if self.debug_window is not None:
            self.debug_window.lift()
            self.debug_window.focus_force()
            return
        
        self.debug_window = Toplevel(self.root)
        self.debug_window.title("🐛 Debug Panel")
        self.debug_window.geometry("440x620")
        self.debug_window.configure(bg='#1e1e1e')
        self.debug_window.transient(self.root)
        self.debug_window.protocol("WM_DELETE_WINDOW", self.close_debug_panel)
        
        Label(self.debug_window, text="🐛 Отладка HandAI",
              font=("Arial", 14, "bold"), bg='#1e1e1e', fg='#00ff88').pack(pady=8)
        
        sys_f = LabelFrame(self.debug_window, text="📡 Система", font=("Arial", 11, "bold"),
                           bg='#1e1e1e', fg='#ffaa00')
        sys_f.pack(fill='x', padx=10, pady=5)
        self._add_row(sys_f, "Модель:", self.debug_vars["model_status"], '#00ff88')
        self._add_row(sys_f, "Режим:", self.debug_vars["pause_status"], '#ffaa00')
        self._add_row(sys_f, "Камера:", self.debug_vars["backend_status"], '#ff6600')
        self._add_row(sys_f, "Рук видно:", self.debug_vars["hands_count"], '#ffffff')
        
        for i in (1, 2):
            hf = LabelFrame(self.debug_window, text=f"✋ Hand {i}", font=("Arial", 11, "bold"),
                            bg='#1e1e1e', fg='#ffaa00')
            hf.pack(fill='x', padx=10, pady=5)
            self._add_row(hf, "Жест:", self.debug_vars[f"hand{i}_pred"], '#00ff88')
            self._add_row(hf, "Уверенность:", self.debug_vars[f"hand{i}_conf"], '#00aaff')
            self._add_row(hf, "Расстояние:", self.debug_vars[f"hand{i}_dist"], '#ffaa00')
            self._add_row(hf, "Стабильность:", self.debug_vars[f"hand{i}_stable"], '#ff66ff')
            self._add_row(hf, "Сторона:", self.debug_vars[f"hand{i}_side"], '#ffffff')
        
        af = LabelFrame(self.debug_window, text="⚡ Действия", font=("Arial", 11, "bold"),
                        bg='#1e1e1e', fg='#ffaa00')
        af.pack(fill='x', padx=10, pady=5)
        self._add_row(af, "Комбинация:", self.debug_vars["combo"], '#ffd700')
        self._add_row(af, "Удержание:", self.debug_vars["hold"], '#ffff00')
        self._add_row(af, "Мышь:", self.debug_vars["mouse"], '#ff00ff')
        self._add_row(af, "Последнее:", self.debug_vars["last_action"], '#00ff88')
        
        Button(self.debug_window, text="✖ Закрыть", command=self.close_debug_panel,
               font=("Arial", 11, "bold"), bg='#aa4400', fg='white',
               width=15, height=2).pack(pady=10)
        
        self._update_debug_panel()
    
    def _add_row(self, parent, label, var, color):
        f = Frame(parent, bg='#1e1e1e')
        f.pack(fill='x', pady=1)
        Label(f, text=label, font=("Consolas", 10), bg='#1e1e1e', fg='#aaaaaa',
              width=13, anchor='w').pack(side='left', padx=5)
        Label(f, textvariable=var, font=("Consolas", 10, "bold"), bg='#1e1e1e',
              fg=color, anchor='w').pack(side='left', fill='x', expand=True)
    
    def close_debug_panel(self):
        if self.debug_window is not None:
            self.debug_window.destroy()
            self.debug_window = None
    
    def _update_debug_panel(self):
        latest = {}
        while not self.debug_queue.empty():
            try:
                latest.update(self.debug_queue.get_nowait())
            except Exception:
                break
        if latest:
            for k, v in latest.items():
                if k in self.debug_vars:
                    self.debug_vars[k].set(v)
        if self.debug_window is not None:
            self.root.after(100, self._update_debug_panel)
    
    def create_context_menu(self, event, key):
        menu = Menu(self.root, tearoff=0, bg='#3b3b3b', fg='white',
                    activebackground='#555555', font=("Arial", 10))
        menu.add_command(label="🗑 Удалить жест", command=lambda: self.delete_gesture(key))
        menu.add_command(label="🔄 Сбросить образцы", command=lambda: self.reset_gesture_samples(key))
        menu.add_separator()
        if key in self.disabled_gestures:
            menu.add_command(label="✅ Включить", command=lambda: self.enable_gesture(key))
        else:
            menu.add_command(label="⏸ Отключить", command=lambda: self.disable_gesture(key))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
    
    def delete_gesture(self, key):
        if not messagebox.askyesno("Подтверждение", f"Удалить '{GESTURES[key]['label']}'?"):
            return
        self.dataset.pop(key, None)
        self.disabled_gestures.discard(key)
        with open(DATASET_FILE, 'w') as f:
            json.dump(self.dataset, f)
        self.status_var.set("🗑 Жест удалён")
        self.root.after(3000, lambda: self.status_var.set("Готов к работе"))
        self._build_gesture_buttons()
    
    def reset_gesture_samples(self, key):
        if not messagebox.askyesno("Подтверждение", f"Сбросить образцы '{GESTURES[key]['label']}'?"):
            return
        if key in self.dataset:
            self.dataset[key] = []
        with open(DATASET_FILE, 'w') as f:
            json.dump(self.dataset, f)
        self.status_var.set("🔄 Образцы сброшены")
        self.root.after(3000, lambda: self.status_var.set("Готов к работе"))
        self._build_gesture_buttons()
    
    def disable_gesture(self, key):
        self.disabled_gestures.add(key)
        self.status_var.set(f"⏸ '{GESTURES[key]['label']}' отключён")
        self.root.after(2000, lambda: self.status_var.set("Готов к работе"))
        self._build_gesture_buttons()
    
    def enable_gesture(self, key):
        self.disabled_gestures.discard(key)
        self.status_var.set(f"✅ '{GESTURES[key]['label']}' включён")
        self.root.after(2000, lambda: self.status_var.set("Готов к работе"))
        self._build_gesture_buttons()
    
    def save_gesture(self, key):
        if self.last_hand_data is None:
            self.status_var.set("⚠ Рука не обнаружена!")
            self.root.after(2000, lambda: self.status_var.set("Готов к работе"))
            return
        self.dataset.setdefault(key, []).append(self.last_hand_data)
        count = len(self.dataset[key])
        self.status_var.set(f"✓ {GESTURES[key]['label']} (всего: {count})")
        self.root.after(3000, lambda: self.status_var.set("Готов к работе"))
        self._build_gesture_buttons()
        with open(DATASET_FILE, 'w') as f:
            json.dump(self.dataset, f)
    
    def _move_mouse(self, current_pos, last_pos):
        if last_pos is None:
            return current_pos
        dx = (current_pos[0] - last_pos[0]) * CAMERA_WIDTH * self.mouse_sensitivity
        dy = (current_pos[1] - last_pos[1]) * CAMERA_HEIGHT * self.mouse_sensitivity
        dx *= self.smoothing_factor
        dy *= self.smoothing_factor
        if abs(dx) > 1 or abs(dy) > 1:
            pyautogui.move(int(dx), int(dy), duration=0.01)
        return current_pos
    
    def _predict_with_cache(self, hand_data):
        if self.model is None:
            return None
        try:
            prediction = self.model.predict([hand_data])[0]
            if (prediction != self._cache_prediction 
                    or self._cache_counter >= self.model_cache_frames):
                probs = self.model.predict_proba([hand_data])[0]
                confidence = float(max(probs))
                distances, _ = self.model.kneighbors([hand_data], n_neighbors=1)
                nearest_distance = float(distances[0][0])
                self._cache = {"confidence": confidence, "distance": nearest_distance}
                self._cache_prediction = prediction
                self._cache_counter = 0
            else:
                self._cache_counter += 1
            
            self.prediction_history.append(prediction)
            if len(self.prediction_history) > self.prediction_history_max:
                self.prediction_history.pop(0)
            
            stable_count = 0
            for i in range(len(self.prediction_history) - 1, -1, -1):
                if self.prediction_history[i] == prediction:
                    stable_count += 1
                else:
                    break
            
            return {
                "prediction": prediction,
                "confidence": self._cache["confidence"],
                "distance": self._cache["distance"],
                "stable": stable_count,
            }
        except Exception:
            return None
    
    def _check_combination(self, gesture1, gesture2):
        if gesture1 is None or gesture2 is None:
            return None
        for key in ((gesture1, gesture2), (gesture2, gesture1)):
            if key in COMBINATIONS:
                return COMBINATIONS[key]
        return None
    
    def _process_hand(self, hand_data, hand_side, current_hand_pos):
        debug = {
            "pred": "—", "conf": "—", "dist": "—", "stable": "—",
            "side": hand_side,
            "hold": "—", "last_action": "—",
            "mouse": "✊ ЗАЖАТА" if self.mouse_grabbed else (
                "🖱️ СВОБОДНОЕ" if self.free_mouse_active else "— отпущена"),
        }
        
        if self.model is None:
            debug["pred"] = "no model"
            return debug
        
        result = self._predict_with_cache(hand_data)
        if result is None:
            debug["pred"] = "error"
            return debug
        
        prediction = result["prediction"]
        debug["pred"] = prediction
        debug["conf"] = f"{result['confidence']:.2f}"
        debug["dist"] = f"{result['distance']:.2f}"
        debug["stable"] = f"{result['stable']}/{self.stability_threshold}"
        
        if hand_side == "left":
            self.left_hand_gesture = prediction
        else:
            self.right_hand_gesture = prediction
        
        passes = (result["confidence"] > self.confidence_threshold
                  and result["stable"] >= self.stability_threshold
                  and result["distance"] < self.distance_threshold)
        if not passes:
            debug["pred"] += " (✗)"
            return debug
        
        if not self.recognition_enabled:
            debug["pred"] += " (⏸)"
            return debug
        
        if prediction in self.disabled_gestures:
            debug["pred"] += " [OFF]"
            return debug
        
        now = time.time()
        gesture_info = GESTURES.get(prediction, {})
        cooldown = gesture_info.get("cooldown", 0.8)
        one_shot = gesture_info.get("one_shot", False)
        hold_time = gesture_info.get("hold_time", 0.0)
        
        if prediction == "mouse_move":
            if not self.free_mouse_active:
                self.free_mouse_active = True
                self.free_mouse_last_pos = current_hand_pos
            self.free_mouse_last_pos = self._move_mouse(current_hand_pos, self.free_mouse_last_pos)
            debug["mouse"] = "🖱️ СВОБОДНОЕ ДВИЖЕНИЕ"
            debug["last_action"] = "🖱️ Двигаю мышь"
            return debug
        
        if self.free_mouse_active and prediction != "mouse_move":
            self.free_mouse_active = False
            self.free_mouse_last_pos = None
        
        if prediction == "mouse_click" and (now - self.last_action_time) > cooldown:
            pyautogui.click()
            self.last_action_time = now
            self.last_prediction = "mouse_click"
            debug["last_action"] = "🖱️ Клик ЛКМ"
            return debug
        
        if prediction == "mouse_grab":
            if not self.mouse_grabbed:
                pyautogui.mouseDown(button='left')
                self.mouse_grabbed = True
                self.last_hand_pos = current_hand_pos
                self.last_action_time = now
                self.last_prediction = "mouse_grab"
                debug["last_action"] = "✊ Зажал мышь"
                debug["mouse"] = "✊ ЗАЖАТА"
            self.last_hand_pos = self._move_mouse(current_hand_pos, self.last_hand_pos)
            return debug
        
        if prediction == "mouse_release":
            if self.mouse_grabbed:
                pyautogui.mouseUp(button='left')
                self.mouse_grabbed = False
                self.last_hand_pos = None
                self.last_action_time = now
                self.last_prediction = "mouse_release"
                debug["last_action"] = "🖐 Отпустил мышь"
                debug["mouse"] = "— отпущена"
            return debug
        
        if one_shot and hold_time > 0:
            if prediction not in self.gesture_hold_start:
                self.gesture_hold_start[prediction] = now
            hold_duration = now - self.gesture_hold_start[prediction]
            progress = min(100, int((hold_duration / hold_time) * 100))
            debug["hold"] = f"{prediction}: {progress}%"
            if hold_duration >= hold_time and (now - self.last_action_time) > cooldown:
                GESTURES[prediction]["action"]()
                self.last_action_time = now
                self.last_prediction = prediction
                del self.gesture_hold_start[prediction]
                debug["last_action"] = f"✓ {gesture_info.get('label', prediction)}"
                debug["hold"] = f"{prediction}: ✓ DONE"
            return debug
        
        if prediction == "empty":
            if self.mouse_grabbed:
                pyautogui.mouseUp(button='left')
                self.mouse_grabbed = False
                self.last_hand_pos = None
                debug["mouse"] = "— отпущена"
            self.last_prediction = "empty"
            self.last_action_time = now
            return debug
        
        if (now - self.last_action_time) > cooldown:
            if one_shot and prediction == self.last_prediction:
                pass
            else:
                if prediction == "scroll_up":
                    pyautogui.scroll(self.scroll_speed)
                elif prediction == "scroll_down":
                    pyautogui.scroll(-self.scroll_speed)
                else:
                    GESTURES[prediction]["action"]()
                self.last_action_time = now
                debug["last_action"] = f"✓ {gesture_info.get('label', prediction)}"
                if not one_shot:
                    self.last_prediction = None
                else:
                    self.last_prediction = prediction
        
        for key in list(self.gesture_hold_start.keys()):
            if key != prediction:
                del self.gesture_hold_start[key]
        
        return debug
    
    def camera_loop(self):
        width = self.config.get("camera_width", CAMERA_WIDTH)
        height = self.config.get("camera_height", CAMERA_HEIGHT)
        
        self.status_var.set("📷 Открываю камеру...")
        cap, backend = open_camera_with_fallback(
            index=self.config.get("camera_index", 0),
            preferred_backend=self.config.get("camera_backend", "AUTO"),
            width=width, height=height
        )
        if cap is None:
            self.status_var.set("❌ Не удалось открыть камеру!")
            self.running = False
            return
        
        self.cap = cap
        self.current_backend = backend
        self.status_var.set(f"📷 Камера {width}×{height} ({backend})")
        self.landmarker = create_landmarker()
        
        frame_count = 0
        start_time = time.time()
        black_counter = 0
        
        while self.running and self.cap.isOpened():
            success, image = self.cap.read()
            if not success:
                continue
            
            if is_frame_black(image):
                black_counter += 1
                if black_counter > 30:
                    self.status_var.set(f"⚠ {backend} чёрный, переключение...")
                    self.cap.release()
                    new_cap, new_backend = switch_camera_backend(
                        backend, self.config.get("camera_index", 0), width, height)
                    if new_cap:
                        self.cap = new_cap
                        backend = new_backend
                        self.current_backend = backend
                        black_counter = 0
                        self.status_var.set(f"📷 Переключено на {backend}")
                        continue
                    else:
                        self.status_var.set("❌ Все бэкенды не работают")
                        break
                continue
            black_counter = 0
            
            frame_count += 1
            image = cv2.flip(image, 1)
            
            if frame_count % FRAME_SKIP != 0:
                if cv2.waitKey(1) & 0xFF == ord('q'):
                    break
                continue
            
            timestamp_ms = int((time.time() - start_time) * 1000)
            result = detect_hands(self.landmarker, image, timestamp_ms)
            
            debug = {
                "model_status": "✅ модель загружена" if self.model else "❌ модель не загружена",
                "pause_status": "⏸ ПАУЗА" if not self.recognition_enabled else "✅ распознавание",
                "backend_status": f"📷 {backend} {width}×{height}",
                "hands_count": "0",
                "combo": "—", "hold": "—",
                "mouse": "—", "last_action": "—",
            }
            
            if result.hand_landmarks:
                debug["hands_count"] = str(len(result.hand_landmarks))
                self.left_hand_gesture = None
                self.right_hand_gesture = None
                
                for hand_idx, hand in enumerate(result.hand_landmarks):
                    draw_landmarks_on_frame(image, hand)
                    hand_data = normalize_landmarks(hand)
                    self.last_hand_data = hand_data
                    palm_x, palm_y = get_palm_center(hand)
                    hand_side = "left" if palm_x > 0.5 else "right"
                    prefix = "hand1" if hand_idx == 0 else "hand2"
                    
                    h_debug = self._process_hand(hand_data, hand_side, (palm_x, palm_y))
                    for k, v in h_debug.items():
                        debug[f"{prefix}_{k}"] = v
                    debug["hold"] = h_debug["hold"]
                    debug["mouse"] = h_debug["mouse"]
                    debug["last_action"] = h_debug["last_action"]
                
                if self.left_hand_gesture and self.right_hand_gesture:
                    combo = self._check_combination(self.left_hand_gesture, self.right_hand_gesture)
                    if combo:
                        debug["combo"] = combo["label"]
                        if self.recognition_enabled:
                            now = time.time()
                            cooldown = combo.get("cooldown", 1.0)
                            if (now - self.combination_cooldown) > cooldown:
                                combo["action"]()
                                self.combination_cooldown = now
                                debug["last_action"] = f"🤝 {combo['label']}"
            else:
                self.last_hand_data = None
                self.prediction_history = []
                self.left_hand_gesture = None
                self.right_hand_gesture = None
                self.gesture_hold_start.clear()
                self._cache = None
                self._cache_prediction = None
                self._cache_counter = 0
            
            try:
                self.debug_queue.put_nowait(debug)
            except Exception:
                pass
            
            cv2.imshow('Camera', image)
            if cv2.waitKey(1) & 0xFF == ord('q'):
                break
        
        if self.mouse_grabbed:
            pyautogui.mouseUp(button='left')
            self.mouse_grabbed = False
            self.last_hand_pos = None
        self.free_mouse_active = False
        
        self.cap.release()
        cv2.destroyAllWindows()
        if self.landmarker:
            self.landmarker.close()
        self.running = False
        self.current_backend = "—"
        self.status_var.set("Камера остановлена")
    
    def start_camera(self):
        if self.running:
            return
        self.running = True
        threading.Thread(target=self.camera_loop, daemon=True).start()
    
    def stop_camera(self):
        self.running = False
        self.status_var.set("⏹ Остановка...")
    
    def train_model(self):
        if not os.path.exists(DATASET_FILE):
            self.status_var.set("⚠ Нет данных!")
            return
        with open(DATASET_FILE, 'r') as f:
            dataset = json.load(f)
        X, y = [], []
        for name, samples in dataset.items():
            for s in samples:
                X.append(s)
                y.append(name)
        if len(set(y)) < 2:
            self.status_var.set("⚠ Нужно минимум 2 жеста!")
            return
        self.status_var.set("🧠 Обучаю...")
        self.root.update()
        min_s = min(len(s) for s in dataset.values())
        n = max(1, min(3, min_s - 1))
        model = KNeighborsClassifier(n_neighbors=n, weights='distance')
        model.fit(X, y)
        joblib.dump(model, MODEL_FILE)
        self.model = model
        self._cache = None
        self._cache_prediction = None
        self._cache_counter = 0
        acc = model.score(X, y)
        self.status_var.set(f"✓ Готово! Точность: {acc:.3f} (k={n})")
    
    def reset_training(self):
        if not messagebox.askyesno("Подтверждение", "Сбросить всё обучение?"):
            return
        self.dataset = {}
        for p in (DATASET_FILE, MODEL_FILE):
            if os.path.exists(p):
                os.remove(p)
        self.model = None
        self._cache = None
        self._cache_prediction = None
        self._cache_counter = 0
        self._build_gesture_buttons()
        self.status_var.set("🗑 Всё сброшено!")
        self.root.after(3000, lambda: self.status_var.set("Готов к работе"))
    
    def toggle_recognition(self):
        self.recognition_enabled = not self.recognition_enabled
        if self.recognition_enabled:
            self.pause_btn.config(text="⏸ Пауза: ВКЛ", bg='#00aa44')
            self.status_var.set("✅ Распознавание включено")
        else:
            self.pause_btn.config(text="⏸ Пауза: ВЫКЛ", bg='#aa4400')
            self.status_var.set("⏸ Распознавание отключено")
        self.root.after(2000, lambda: self.status_var.set("Готов к работе"))
    
    def toggle_autostart(self):
        if self.autostart_var.get() == "on":
            if not enable_autostart():
                self.autostart_var.set("off")
                self.status_var.set("❌ Не удалось включить")
            else:
                self.status_var.set("🚀 Автозапуск ВКЛ")
        else:
            if not disable_autostart():
                self.autostart_var.set("on")
                self.status_var.set("❌ Не удалось выключить")
            else:
                self.status_var.set("🚀 Автозапуск ВЫКЛ")
        self.root.after(2000, lambda: self.status_var.set("Готов к работе"))
    
    def create_tray_icon(self):
        try:
            icon_image = Image.open('icon.png').convert('RGBA').resize((64, 64), Image.LANCZOS)
        except Exception:
            icon_image = Image.new('RGBA', (64, 64), (0, 0, 0, 0))
            d = ImageDraw.Draw(icon_image)
            d.ellipse([4, 4, 60, 60], fill=(0, 170, 68, 255), outline=(255, 255, 255, 255))
            d.text((22, 18), "✋", fill=(255, 255, 255, 255))
        
        menu = pystray.Menu(
            pystray.MenuItem("🖐 Показать", lambda: self.show_from_tray(), default=True),
            pystray.MenuItem("⏹ Скрыть", lambda: self.hide_to_tray()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem(
                lambda item: "⏸ Пауза: ВКЛ" if self.recognition_enabled else "▶ Распознавание: ВЫКЛ",
                lambda: self.toggle_recognition_from_tray()),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("🐛 Отладка", lambda: self.root.after(0, self.open_debug_panel)),
            pystray.MenuItem("💛 Boosty", lambda: webbrowser.open(BOOSTY_URL)),
            pystray.MenuItem("🚪 Выйти", lambda: self.exit_app()),
        )
        self.tray_icon = pystray.Icon("HandAI", icon_image, "Hand AI", menu)
        threading.Thread(target=self.tray_icon.run, daemon=True).start()
    
    def show_from_tray(self):
        self.root.after(0, self._show_window)
    
    def _show_window(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
    
    def hide_to_tray(self):
        self.root.after(0, self.root.withdraw)
    
    def toggle_recognition_from_tray(self):
        self.root.after(0, self.toggle_recognition)
        if hasattr(self, 'tray_icon'):
            self.tray_icon.update_menu()
    
    def on_closing(self):
        self.hide_to_tray()
        self.status_var.set("📌 Свёрнуто в трей")
        if hasattr(self, 'tray_icon'):
            self.tray_icon.notify("Работает в фоне", "Hand AI")
    
    def exit_app(self):
        self.running = False
        time.sleep(0.5)
        if self.mouse_grabbed:
            try: pyautogui.mouseUp(button='left')
            except Exception: pass
        self.free_mouse_active = False
        if self.cap is not None:
            try: self.cap.release()
            except Exception: pass
        if self.landmarker is not None:
            try: self.landmarker.close()
            except Exception: pass
        self.close_debug_panel()
        self.root.after(0, self.root.destroy)
    
    def run(self):
        self.root.mainloop()

if __name__ == "__main__":
    app = HandAIGUI()
    app.run()