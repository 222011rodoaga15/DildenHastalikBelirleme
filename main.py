import base64
import io
import json
import os
import re
import sys
import threading
import time
import warnings
from tkinter import filedialog

warnings.filterwarnings("ignore", category=FutureWarning)

import cv2
import customtkinter as ctk
import google.generativeai as genai
import requests
from PIL import Image, ImageTk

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
GEMINI_MODEL = "gemini-3.1-flash-lite"

if GEMINI_API_KEY:
    genai.configure(api_key=GEMINI_API_KEY)

with open(os.path.join(BASE_DIR, "rules.json"), "r", encoding="utf-8") as f:
    RULES = json.load(f)

COLOR_KEYS = ", ".join(RULES.keys())

COMPACT_PROMPT = (
    f"Dil fotosunu incele. Korkutucu kesin tani koyma; sadece yumusak olasilik yaz.\n"
    f"Şu öncelik hiyerarşisine göre incele ve en baskın durumu seç:\n"
    f"1. Kalite/netlik sorunu veya renk kalıntısı varsa: 'belirsiz_dusuk_kaliteli_goruntu'\n"
    f"2. Yapısal anomali varsa: cografik_harita_desenli, catlak_yarikli, kenari_dis_izli, aftli_yarali, kabarcikli_sivilceli, sis_buyumus, orta_hat_cizgili_veya_oluklu, tek_tarafli_renk_veya_leke\n"
    f"3. Doku/renk kombinasyonu varsa: siyah_tuylu, kirmizi_cilek, kirmizi_duz_parlak, beyaz_ag_desenli, benekli_noktali_kirmizi_beyaz, kenar_kirmizi_orta_beyaz, koyu_mor_siyah_leke_pigmentli\n"
    f"4. Yüzey kaplaması/renk varsa: kalin_kapli_agir_gorunumlu, ince_kuru_catlak_yuzeyli, beyaz_tabakali, sari_tabakali, turuncu, kahverengi, mor_mavimsi, yesil, gri_kurşuni, soluk_pembe, normal_pembe\n"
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
            return format_result(genai.GenerativeModel("gemini-3.5-flash-lite").generate_content([COMPACT_PROMPT, small_img], generation_config={"max_output_tokens": 160, "temperature": 0.2}).text, "Gemini 3.5 Flash Lite")
        except Exception as e:
            err = f"Hata oluştu (Gemini 3.5): {e}"
            return err, err

    if secim == "Gemini 3.1 Flash Lite":
        try:
            return format_result(genai.GenerativeModel("gemini-3.1-flash-lite").generate_content([COMPACT_PROMPT, small_img], generation_config={"max_output_tokens": 160, "temperature": 0.2}).text, "Gemini 3.1 Flash Lite")
        except Exception as e:
            err = f"Hata oluştu (Gemini 3.1): {e}"
            return err, err

    if secim == "Muse Ember 1.1 (OpenRouter)":
        try:
            return format_result(analiz_openrouter(small_img), "Muse Ember 1.1")
        except Exception as e:
            err = f"Hata oluştu (Muse Ember 1.1): {e}"
            return err, err

    # Otomatik mod (Önce 3.5, sonra 3.1, sonra OpenRouter)
    hatalar = []
    for model_name in ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]:
        try:
            return format_result(genai.GenerativeModel(model_name).generate_content([COMPACT_PROMPT, small_img], generation_config={"max_output_tokens": 160, "temperature": 0.2}).text, f"{model_name}")
        except Exception as e:
            hatalar.append(f"{model_name}: {e}")

    try:
        return format_result(analiz_openrouter(small_img), "Muse Ember 1.1 - Yedek")
    except Exception as e:
        hatalar.append(f"Muse Ember 1.1: {e}")

    err = "Hata oluştu:\n" + "\n".join(hatalar)
    return err, err


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        ctk.set_appearance_mode("Dark")
        self.title("Dil Sağlığı Asistanı")
        self.geometry("760x780")
        self.resizable(False, False)

        self.models_list = [
            "Gemini 3.5 Flash Lite",
            "Gemini 3.1 Flash Lite",
            "Otomatik (Gemini -> Muse)",
            "Muse Ember 1.1 (OpenRouter)",
        ]
        self.model_index = 0
        self.model_var = ctk.StringVar(value=self.models_list[0])

        # Ana layout: Ust kisim (Kamera alani + Sag butonlar), Alt kisim (Sekmeler)
        top_frame = ctk.CTkFrame(self, fg_color="transparent")
        top_frame.pack(fill="x", padx=20, pady=(15, 10))

        # Sol taraf: Kamera onizleme kutusu (260x220)
        self.cam_frame = ctk.CTkFrame(top_frame, width=260, height=220, fg_color="#2b2b2b", corner_radius=12)
        self.cam_frame.pack(side="left", padx=(0, 15))
        self.cam_frame.pack_propagate(False)

        self.cam_label = ctk.CTkLabel(self.cam_frame, text="KAMERA", font=("Arial", 20, "bold"), text_color="#d0d0d0")
        self.cam_label.pack(expand=True, fill="both")

        # Kirmizi cekim tusu (Beyaz kare emoji icinde: ⏹)
        self.btn_capture = ctk.CTkButton(
            self.cam_frame,
            text="⏹",
            font=("Arial", 22),
            fg_color="#ff3b30",
            hover_color="#e02a20",
            text_color="white",
            width=50,
            height=50,
            corner_radius=25,
            command=self.fotograf_cek_tetikle
        )
        self.btn_capture.place(relx=0.5, rely=0.82, anchor="center")

        # Sag taraf: Butonlar ve model bilgisi
        right_panel = ctk.CTkFrame(top_frame, fg_color="transparent")
        right_panel.pack(side="left", fill="both", expand=True)

        self.btn_cam_on = ctk.CTkButton(
            right_panel,
            text="Kamera",
            font=("Arial", 16, "bold"),
            fg_color="#3a3a3a",
            hover_color="#4a4a4a",
            text_color="white",
            height=60,
            corner_radius=10,
            command=self.kamera_ac_kapat
        )
        self.btn_cam_on.pack(fill="x", pady=(10, 15))

        self.btn_file = ctk.CTkButton(
            right_panel,
            text="Fotoğraf Seç",
            font=("Arial", 16, "bold"),
            fg_color="#3a3a3a",
            hover_color="#4a4a4a",
            text_color="white",
            height=60,
            corner_radius=10,
            command=self.dosyadan_sec
        )
        self.btn_file.pack(fill="x", pady=(0, 10))

        self.model_info_label = ctk.CTkLabel(
            right_panel,
            text=f"Model: {self.model_var.get()}\n[F2 ile Değiştir]",
            font=("Arial", 12),
            text_color="#888888",
            justify="center"
        )
        self.model_info_label.pack(pady=(5, 0))

        # Alt kisim: Sekmeler (Sebepler ve Hastalık Belirtileri yan yana)
        tabs_frame = ctk.CTkFrame(self, fg_color="transparent")
        tabs_frame.pack(fill="both", expand=True, padx=20, pady=(0, 20))

        self.tabs = ctk.CTkTabview(tabs_frame, width=720, height=440)
        self.tabs.pack(fill="both", expand=True)

        tab_sebepler = self.tabs.add("SEBEPLER")
        tab_belirtiler = self.tabs.add("Hastalık Belirtileri")

        self.sebepler_box = ctk.CTkTextbox(tab_sebepler, wrap="word", font=("Arial", 13), fg_color="#1e1e1e", text_color="#ffffff")
        self.sebepler_box.pack(fill="both", expand=True, padx=5, pady=5)

        self.belirtiler_box = ctk.CTkTextbox(tab_belirtiler, wrap="word", font=("Arial", 13), fg_color="#1e1e1e", text_color="#ffffff")
        self.belirtiler_box.pack(fill="both", expand=True, padx=5, pady=5)

        # Klavye kisayolu: F2 ile model degistirme
        self.bind("<F2>", self.model_degistir_f2)

        # Kamera akis degiskenleri
        self.is_camera_active = False
        self._cam_gen = 0
        self._blank_img = None
        self.camera_thread = None
        self.current_frame = None

    def model_degistir_f2(self, event=None):
        self.model_index = (self.model_index + 1) % len(self.models_list)
        yeni_model = self.models_list[self.model_index]
        self.model_var.set(yeni_model)
        self.model_info_label.configure(text=f"Model: {yeni_model}\n[F2 ile Değiştir]")

    def _set_tabs_text(self, sebepler_text, belirtiler_text):
        self.sebepler_box.delete("1.0", "end")
        self.sebepler_box.insert("1.0", sebepler_text)
        self.belirtiler_box.delete("1.0", "end")
        self.belirtiler_box.insert("1.0", belirtiler_text)

    def _analiz_baslat(self, img_pil):
        if self.is_camera_active:
            self.kamera_kapat()
        self._set_tabs_text("Analiz ediliyor...", "Analiz ediliyor...")
        secim = self.model_var.get()

        def worker():
            sebepler, belirtiler = analiz_et_pil(img_pil, secim)
            self.after(0, lambda: self._analiz_bitti(sebepler, belirtiler))

        threading.Thread(target=worker, daemon=True).start()

    def _analiz_bitti(self, sebepler, belirtiler):
        self._set_tabs_text(sebepler, belirtiler)

    def kamera_ac_kapat(self):
        if self.is_camera_active:
            self.kamera_kapat()
        else:
            self.kamera_ac()

    def _open_capture(self):
        backends = []
        if sys.platform.startswith("win"):
            backends.append(cv2.CAP_DSHOW)
        elif sys.platform.startswith("linux"):
            backends.append(cv2.CAP_V4L2)
        backends.append(cv2.CAP_ANY)
        for be in backends:
            cap = cv2.VideoCapture(0, be)
            if cap.isOpened():
                return cap
            cap.release()
        return None

    def _cam_ui_reset(self):
        if self._blank_img is None:
            blank = Image.new("RGB", (260, 220), "#2b2b2b")
            self._blank_img = ctk.CTkImage(light_image=blank, dark_image=blank, size=(260, 220))
        self.btn_cam_on.configure(text="Kamera", fg_color="#3a3a3a", hover_color="#4a4a4a")
        # image=None son kareyi temizlemiyor; bos bir gorselle degistiriyoruz
        self.cam_label.configure(image=self._blank_img, text="KAMERA", font=("Arial", 20, "bold"))
        self.cam_label.image = self._blank_img

    def kamera_ac(self):
        # Onceki thread hala kapaniyorsa bitmesini bekle (kamera serbest kalsin)
        if self.camera_thread and self.camera_thread.is_alive():
            self.camera_thread.join(timeout=2)

        self.current_frame = None
        self.is_camera_active = True
        self._cam_gen += 1
        gen = self._cam_gen
        self.btn_cam_on.configure(text="Kamerayı Kapat", fg_color="#a83232", hover_color="#822525")
        self.cam_label.configure(text="")

        def cam_failed():
            if gen != self._cam_gen:
                return
            self.is_camera_active = False
            self._cam_ui_reset()
            self._set_tabs_text("Kamera bulunamadı!", "Kamera bulunamadı!")

        def worker():
            # Kamerayi acan thread kapatir: acma/kapama ayni yerde, yaris durumu yok
            cap = None
            for _ in range(3):
                cap = self._open_capture()
                if cap is not None:
                    break
                time.sleep(0.4)
            if cap is None:
                try:
                    self.after(0, cam_failed)
                except Exception:
                    pass
                return
            try:
                while self.is_camera_active and gen == self._cam_gen:
                    ret, frame = cap.read()
                    if not ret:
                        time.sleep(0.03)
                        continue
                    self.current_frame = frame.copy()
                    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                    img_pil = Image.fromarray(rgb).resize((260, 220))

                    def update_ui(pil=img_pil):
                        if not self.is_camera_active or gen != self._cam_gen:
                            return
                        img = ctk.CTkImage(light_image=pil, dark_image=pil, size=(260, 220))
                        self.cam_label.configure(image=img, text="")
                        self.cam_label.image = img
                        self.btn_capture.lift()

                    try:
                        self.after(0, update_ui)
                    except Exception:
                        break
                    time.sleep(0.04)
            finally:
                cap.release()

        self.camera_thread = threading.Thread(target=worker, daemon=True)
        self.camera_thread.start()

    def kamera_kapat(self):
        self.is_camera_active = False
        self._cam_gen += 1
        t = self.camera_thread
        if t and t.is_alive():
            t.join(timeout=2)
        self.current_frame = None
        self._cam_ui_reset()

    def fotograf_cek_tetikle(self):
        if not self.is_camera_active or self.current_frame is None:
            self._set_tabs_text("Önce kamerayı açın ve canlı görüntü alın.", "Önce kamerayı açın ve canlı görüntü alın.")
            return

        frame_rgb = cv2.cvtColor(self.current_frame, cv2.COLOR_BGR2RGB)
        img_pil = Image.fromarray(frame_rgb)
        self._analiz_baslat(img_pil)

    def dosyadan_sec(self):
        if self.is_camera_active:
            self.kamera_kapat()
        file_path = filedialog.askopenfilename(
            filetypes=[("Görseller", "*.png *.jpg *.jpeg *.webp *.bmp")]
        )
        if file_path:
            img_pil = Image.open(file_path)
            self._analiz_baslat(img_pil)


if __name__ == "__main__":
    app = App()
    app.mainloop()
