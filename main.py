import os
import sys
import json
import threading
import io
import time
from contextlib import redirect_stdout
from datetime import datetime
from dotenv import load_dotenv
from flask import Flask
import telebot

# --- IMPORT DARI FILE ASLI ANDA ---
from app.service.git import check_for_updates
from app.client.engsel import (
    get_balance,
    get_tiering_info,
)
from app.client.famplan import validate_msisdn
from app.service.auth import AuthInstance
from app.menus.package import show_package_details
from app.menus.purchase import purchase_by_family
# Import lain dibiarkan ada agar tidak error jika nanti mau dikembangkan
from app.menus.payment import show_transaction_history
from app.menus.famplan import show_family_info
from app.menus.circle import show_circle_info
from app.client.registration import dukcapil

load_dotenv()

# ==========================================
# 1. FLASK SERVER (KEEP ALIVE)
# ==========================================
app = Flask(__name__)

@app.route('/')
def home():
    return "XL BOT IS RUNNING. Keep this URL alive."

def run_flask():
    # Menjalankan di port 8080
    app.run(host='0.0.0.0', port=8080)

# ==========================================
# 2. BOT SETUP
# ==========================================
API_KEY = os.environ.get('BOT_TOKEN')
if not API_KEY:
    print("ERROR: BOT_TOKEN belum diset di Secrets/Environment Variables!")
    sys.exit(1)

bot = telebot.TeleBot(API_KEY)

# ==========================================
# 3. UTILITY FUNCTIONS
# ==========================================

def capture_output(func, *args, **kwargs):
    """
    Menjalankan fungsi library yang menggunakan print(),
    tapi menangkap teksnya untuk dikirim ke Telegram.
    """
    f = io.StringIO()
    with redirect_stdout(f):
        try:
            func(*args, **kwargs)
        except Exception as e:
            print(f"Error Runtime: {e}")
    return f.getvalue()

def get_profile_text():
    """
    Mengambil data profil user aktif untuk tampilan menu.
    """
    active_user = AuthInstance.get_active_user()
    if not active_user:
        return "⚠️ **Belum Login**\nSilakan pilih menu Login terlebih dahulu."

    try:
        # Logic ambil balance (dari main.py asli)
        balance = get_balance(AuthInstance.api_key, active_user["tokens"]["id_token"])
        balance_remaining = balance.get("remaining", 0)
        balance_expired_at = balance.get("expired_at", 0)
        expired_at_dt = datetime.fromtimestamp(balance_expired_at).strftime("%Y-%m-%d")
        
        # Logic ambil poin
        point_info = ""
        if active_user["subscription_type"] == "PREPAID":
            try:
                tiering_data = get_tiering_info(AuthInstance.api_key, active_user["tokens"])
                tier = tiering_data.get("tier", 0)
                current_point = tiering_data.get("current_point", 0)
                point_info = f"\n⭐ Poin: {current_point} (Tier {tier})"
            except:
                pass

        msg = (
            f"👤 **INFO AKUN**\n"
            f"📱 `{active_user['number']}`\n"
            f"💰 Pulsa: Rp {balance_remaining:,}\n"
            f"📅 Masa Aktif: {expired_at_dt}"
            f"{point_info}\n"
            f"🏷️ Tipe: {active_user['subscription_type']}"
        )
        return msg
    except Exception as e:
        return f"❌ Gagal mengambil profil: {str(e)}"

# ==========================================
# 4. MENU LOGIC & HANDLERS
# ==========================================

@bot.message_handler(commands=['start', 'menu'])
def send_main_menu(message):
    """Menampilkan Menu Utama Interaktif"""
    
    profile_info = get_profile_text()
    
    menu_text = (
        f"{profile_info}\n"
        f"=========================\n"
        f"**MAIN MENU**\n"
        f"1. 🔑 Login / Ganti Akun\n"
        f"2. 📦 Cek Paket (WIP)\n"
        f"3. 🛒 Beli via Option Code\n"
        f"4. 👨‍👩‍👧 Beli via Family Code (Loop)\n"
        f"5. 🔢 Validasi MSISDN\n"
        f"99. 🔄 Refresh Menu\n\n"
        f"👉 *Balas dengan angka menu (contoh: 1)*"
    )
    
    msg = bot.reply_to(message, menu_text, parse_mode="Markdown")
    
    # PENTING: Daftarkan handler untuk menangkap balasan angka user
    bot.register_next_step_handler(msg, process_menu_choice)

def process_menu_choice(message):
    """Memproses angka pilihan user"""
    try:
        choice = message.text.strip()
    except AttributeError:
        # Jika user mengirim stiker/gambar, abaikan dan kembali ke menu
        send_main_menu(message)
        return

    if choice == '1':
        msg = bot.reply_to(message, "📱 **Login Manual**\nMasukkan Nomor HP (format 628xxx):")
        bot.register_next_step_handler(msg, step_login_process)
        
    elif choice == '2':
        bot.reply_to(message, "Fitur Lihat Paket belum diporting ke Bot (karena output terlalu panjang).")
        time.sleep(1)
        send_main_menu(message)
        
    elif choice == '3': # Menu 5 di script asli
        msg = bot.reply_to(message, "🛒 **Beli Option Code**\nMasukkan Option Code:")
        bot.register_next_step_handler(msg, step_buy_option)
        
    elif choice == '4': # Menu 7 di script asli
        msg = bot.reply_to(message, "👨‍👩‍👧 **Beli Family Code (Loop)**\nMasukkan Family Code:")
        bot.register_next_step_handler(msg, step_buy_family)

    elif choice == '5':
        msg = bot.reply_to(message, "🔍 **Validasi MSISDN**\nMasukkan Nomor HP:")
        bot.register_next_step_handler(msg, step_validate_msisdn)
        
    elif choice == '99':
        send_main_menu(message)
        
    else:
        bot.reply_to(message, "❌ Pilihan tidak valid. Ketik /menu untuk ulang.")

# --- LANGKAH PROSES (STEP HANDLERS) ---

def step_login_process(message):
    target_number = message.text.strip()
    
    # Validasi format sederhana
    if not target_number.isdigit() or not target_number.startswith("62"):
        bot.reply_to(message, "⚠️ Format salah. Harus angka diawali 62 (contoh: 62812345678).\n\nKetik /menu untuk ulang.")
        return

    try:
        # Logic set user (bypass show_account_menu yang pakai input)
        AuthInstance.set_active_user(target_number)
        
        active = AuthInstance.get_active_user()
        if active and active['number'] == target_number:
            bot.reply_to(message, f"✅ **Berhasil Login!**\nSekarang aktif: `{target_number}`", parse_mode="Markdown")
        else:
            bot.reply_to(message, f"❌ **Gagal Login.**\nPastikan nomor `{target_number}` sudah pernah login di terminal sebelumnya (ada di database lokal).", parse_mode="Markdown")
            
    except Exception as e:
        bot.reply_to(message, f"Error System: {e}")
    
    # Tampilkan menu lagi setelah selesai
    time.sleep(1)
    send_main_menu(message)

def step_buy_option(message):
    option_code = message.text.strip()
    
    active_user = AuthInstance.get_active_user()
    if not active_user:
        bot.reply_to(message, "⚠️ Login dulu!")
        send_main_menu(message)
        return

    bot.reply_to(message, f"⏳ Memproses Option Code: {option_code}...")
    
    # Jalankan fungsi asli dengan capture output
    output = capture_output(
        show_package_details,
        AuthInstance.api_key,
        active_user["tokens"],
        option_code,
        False # parameter buy_now/confirm (sesuaikan logic library)
    )
    
    # Kirim hasil (potong jika terlalu panjang)
    if len(output) > 4000: output = output[:4000]
    if not output.strip(): output = "Selesai (Tidak ada output teks)."
    
    bot.reply_to(message, f"📝 **Hasil Transaksi:**\n\n{output}")
    
    # Tampilkan menu lagi
    send_main_menu(message)

def step_buy_family(message):
    family_code = message.text.strip()
    
    bot.reply_to(message, f"🚀 **Memulai Loop Pembelian**\nTarget: {family_code}\nMohon tunggu, bot akan hening saat memproses...")
    
    # Logic pembelian loop (Menu 7 asli)
    # Kita set otomatis parameter agar tidak minta input()
    output = capture_output(
        purchase_by_family,
        family_code=family_code,
        use_decoy=False,       # Default No
        pause_on_success=False,# WAJIB False agar tidak macet
        delay_seconds=0,       # Default 0
        start_from_option=1    # Default 1
    )
    
    # Formatting output agar muat di Telegram
    if len(output) > 4000:
        output = output[:2000] + "\n\n... [LOG DIPOTONG KARENA KEPANJANGAN] ...\n\n" + output[-1500:]
    
    if not output.strip(): output = "Proses selesai."

    bot.reply_to(message, f"📝 **Laporan Pembelian:**\n\n{output}")
    send_main_menu(message)

def step_validate_msisdn(message):
    msisdn = message.text.strip()
    active_user = AuthInstance.get_active_user()
    
    if not active_user:
        bot.reply_to(message, "Login dulu.")
        send_main_menu(message)
        return

    bot.reply_to(message, "⏳ Memeriksa...")
    
    output = capture_output(
        validate_msisdn,
        AuthInstance.api_key,
        active_user["tokens"],
        msisdn
    )
    
    # Karena function validate_msisdn return dict, capture_output mungkin kosong jika dia return value bukan print
    # Kita coba panggil manual kalau output kosong, atau kita bungkus logic printnya
    if not output.strip():
        # Coba panggil langsung dan format json
        res = validate_msisdn(AuthInstance.api_key, active_user["tokens"], msisdn)
        output = json.dumps(res, indent=2)

    bot.reply_to(message, f"🔍 **Hasil Validasi:**\n```json\n{output}\n```", parse_mode="Markdown")
    send_main_menu(message)

# ==========================================
# 5. MAIN EXECUTION
# ==========================================
if __name__ == "__main__":
    print("--- MEMULAI SISTEM BOT ---")
    
    # 1. Cek Update (Logic asli)
    try:
        print("Checking Git updates...")
        # check_for_updates() # Uncomment jika ingin aktifkan auto-update
    except:
        pass

    # 2. Start Flask Server (Thread Terpisah)
    t = threading.Thread(target=run_flask)
    t.daemon = True
    t.start()
    print("✅ Flask Server siap di port 8080 (Gunakan URL untuk UptimeRobot)")

    # 3. Start Bot Polling
    print("✅ Bot Telegram mulai mendengarkan pesan...")
    try:
        bot.infinity_polling()
    except KeyboardInterrupt:
        print("Bot dimatikan.")
    except Exception as e:
        print(f"Critical Error: {e}")