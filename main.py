import base64
import io
import json
import os
import re
import threading
import warnings
from tkinter import filedialog

warnings.filterwarnings("ignore", category=FutureWarning)

import cv2
import customtkinter as ctk
import google.generativeai as genai
import requests
from PIL import Image

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def load_env(path):
    if not os.path.exists(path):
        return
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ.setdefault(k.strip(), v.strip())


load_env(os.path.join(BASE_DIR, ".env"))

OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
OPENROUTER_MODEL = "meta/muse-ember-1.1:free"
GEMINI_MODEL = "gemini-3.5-flash-lite"

if GEMINI_API_KEY:
    genai.configure(api_key=GEMINI_API_KEY)

with open(os.path.join(BASE_DIR, "rules.json"), "r", encoding="utf-8") as f:
    RULES = json.load(f)

COLOR_KEYS = ", ".join(RULES.keys())

# Token tasarrufu icin kisa prompt; ayrintili listeler lokal rules.json'dan cekilir.
COMPACT_PROMPT = (
    f"Dil fotosunu incele. Korkutucu kesin tani koyma; sadece yumusak olasilik yaz.\n"
    f"Sadece tek JSON dondur:\n"
    f'{{"net":true/false,"renk":"{COLOR_KEYS} veya belirsiz","gozlem":"tek kisa cumle"}}\n'
    f"Dil yoksa veya bulaniksa net=false yap."
)


def prepare_image(img_pil):
    img = img_pil.convert("RGB")
    img.thumbnail((512, 512))
    return img


def parse_ai_json(raw_text):
    match = re.search(r"\{.*\}", raw_text, re.DOTALL)
    if not match:
        return None
    try:
        return json.loads(match.group(0))
    except json.JSONDecodeError:
        return None


def format_result(raw_text, source_label):
    data = parse_ai_json(raw_text)
    if not data:
        return raw_text, raw_text

    if not data.get("net", True):
        msg = "Daha net bir dil fotoğrafı çekin veya seçin lütfen."
        return msg, msg

    renk = str(data.get("renk", "")).strip().lower()
    gozlem = str(data.get("gozlem", "")).strip()
    info = RULES.get(renk)

    if not info:
        msg = f"[{source_label}]\nGözlem: {gozlem or raw_text}\n\nRenk kategorisi net eşleşmedi."
        return msg, msg

    baslik = info["baslik"]
    sebepler_list = "\n".join(f"• {item}" for item in info["sebepler"])
    belirtiler_list = "\n".join(f"• {item}" for item in info["belirtiler"])

    sebepler_text = (
        f"[{source_label}] — {baslik}\n"
        f"Gözlem: {gozlem}\n\n"
        f"Olası Günlük Sebepler:\n{sebepler_list}"
    )
    belirtiler_text = (
        f"[{source_label}] — {baslik}\n"
        f"Gözlem: {gozlem}\n\n"
        f"Olası Hastalık Belirtileri (Bilgilendirme):\n{belirtiler_list}\n\n"
        f"Not: Bunlar kesin tanı değildir; uzun süren durumlarda doktora danışmanız önerilir."
    )
    return sebepler_text, belirtiler_text


def analiz_openrouter(img_pil):
    if not OPENROUTER_API_KEY:
        raise RuntimeError("OPENROUTER_API_KEY tanımlı değil.")

    buf = io.BytesIO()
    img_pil.save(buf, format="JPEG", quality=80)
    b64 = base64.b64encode(buf.getvalue()).decode("utf-8")

    resp = requests.post(
        "https://openrouter.ai/api/v1/chat/completions",
        headers={
            "Authorization": f"Bearer {OPENROUTER_API_KEY}",
            "Content-Type": "application/json",
        },
        json={
            "model": OPENROUTER_MODEL,
            "max_tokens": 160,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": COMPACT_PROMPT},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
                        },
                    ],
                }
            ],
        },
        timeout=45,
    )
    if resp.status_code != 200:
        raise RuntimeError(f"OpenRouter {resp.status_code}: {resp.text}")
    return resp.json()["choices"][0]["message"]["content"]


def analiz_gemini(img_pil):
    if not GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY tanımlı değil.")
    model = genai.GenerativeModel(GEMINI_MODEL)
    response = model.generate_content(
        [COMPACT_PROMPT, img_pil],
        generation_config={"max_output_tokens": 160, "temperature": 0.2},
    )
    return response.text


def analiz_et_pil(img_pil, secim):
    small_img = prepare_image(img_pil)

    if secim == "Gemini 3.5 Flash Lite":
        try:
            return format_result(analiz_gemini(small_img), "Gemini 3.5 Flash Lite")
        except Exception as e:
            err = f"Hata oluştu (Gemini 3.5 Flash Lite): {e}"
            return err, err

    if secim == "Muse Ember 1.1 (OpenRouter)":
        try:
            return format_result(analiz_openrouter(small_img), "Muse Ember 1.1")
        except Exception as e:
            err = f"Hata oluştu (Muse Ember 1.1): {e}"
            return err, err

    hatalar = []
    try:
        return format_result(analiz_gemini(small_img), "Gemini 3.5 Flash Lite")
    except Exception as e:
        hatalar.append(f"Gemini 3.5 Flash Lite: {e}")

    try:
        return format_result(analiz_openrouter(small_img), "Muse Ember 1.1 - Yedek")
    except Exception as e:
        hatalar.append(f"Muse Ember 1.1: {e}")

    err = "Hata oluştu:\n" + "\n".join(hatalar)
    return err, err


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("Dil Sağlığı Asistanı")
        self.geometry("660x740")

        self.label = ctk.CTkLabel(
            self,
            text="Kameradan veya Dosyadan Dilinizi Analiz Edin\n(Sadece genel bilgilendirme — kesin tanı değildir)",
            font=("Arial", 16),
        )
        self.label.pack(pady=(18, 8))

        self.model_var = ctk.StringVar(value="Gemini 3.5 Flash Lite")
        self.model_menu = ctk.CTkOptionMenu(
            self,
            values=[
                "Gemini 3.5 Flash Lite",
                "Otomatik (Gemini -> Muse)",
                "Muse Ember 1.1 (OpenRouter)",
            ],
            variable=self.model_var,
            width=260,
        )
        self.model_menu.pack(pady=(0, 10))

        self.tabs = ctk.CTkTabview(self, width=580, height=430)
        self.tabs.pack(pady=10, padx=20, fill="both", expand=True)

        tab_sebepler = self.tabs.add("Sebepler")
        tab_belirtiler = self.tabs.add("Hastalık Belirtileri")

        self.sebepler_box = ctk.CTkTextbox(tab_sebepler, wrap="word", font=("Arial", 13))
        self.sebepler_box.pack(fill="both", expand=True, padx=8, pady=8)

        self.belirtiler_box = ctk.CTkTextbox(tab_belirtiler, wrap="word", font=("Arial", 13))
        self.belirtiler_box.pack(fill="both", expand=True, padx=8, pady=8)

        btn_frame = ctk.CTkFrame(self, fg_color="transparent")
        btn_frame.pack(pady=14)

        self.btn_cam = ctk.CTkButton(
            btn_frame, text="Kameradan Çek", command=self.kameradan_cek
        )
        self.btn_cam.pack(side="left", padx=10)

        self.btn_file = ctk.CTkButton(
            btn_frame, text="Dosyadan Seç", command=self.dosyadan_sec
        )
        self.btn_file.pack(side="left", padx=10)

    def _set_tabs_text(self, sebepler_text, belirtiler_text):
        self.sebepler_box.delete("1.0", "end")
        self.sebepler_box.insert("1.0", sebepler_text)
        self.belirtiler_box.delete("1.0", "end")
        self.belirtiler_box.insert("1.0", belirtiler_text)

    def _analiz_baslat(self, img_pil):
        self.btn_cam.configure(state="disabled")
        self.btn_file.configure(state="disabled")
        self._set_tabs_text("Analiz ediliyor...", "Analiz ediliyor...")
        secim = self.model_var.get()

        def worker():
            sebepler, belirtiler = analiz_et_pil(img_pil, secim)
            self.after(0, lambda: self._analiz_bitti(sebepler, belirtiler))

        threading.Thread(target=worker, daemon=True).start()

    def _analiz_bitti(self, sebepler, belirtiler):
        self._set_tabs_text(sebepler, belirtiler)
        self.btn_cam.configure(state="normal")
        self.btn_file.configure(state="normal")

    def kameradan_cek(self):
        self._set_tabs_text(
            "Kamera hazırlanıyor... (SPACE/ENTER: Çek, ESC: İptal)",
            "Kamera hazırlanıyor...",
        )
        self.update()

        cap = cv2.VideoCapture(0)
        if not cap.isOpened():
            self._set_tabs_text("Kamera bulunamadı!", "Kamera bulunamadı!")
            return

        win_name = "Fotograf Cek (SPACE/ENTER: Cek, ESC: Iptal)"
        cv2.namedWindow(win_name)
        frame = None

        while True:
            ret, current = cap.read()
            if not ret:
                break
            cv2.imshow(win_name, current)
            key = cv2.waitKey(1) & 0xFF
            if key in (32, 13):
                frame = current
                break
            if key == 27:
                break

        cap.release()
        cv2.destroyAllWindows()

        if frame is None:
            self._set_tabs_text("Çekim iptal edildi.", "Çekim iptal edildi.")
            return

        img_pil = Image.fromarray(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        self._analiz_baslat(img_pil)

    def dosyadan_sec(self):
        file_path = filedialog.askopenfilename(
            filetypes=[("Görseller", "*.png *.jpg *.jpeg *.webp *.bmp")]
        )
        if file_path:
            img_pil = Image.open(file_path)
            self._analiz_baslat(img_pil)


if __name__ == "__main__":
    app = App()
    app.mainloop()
