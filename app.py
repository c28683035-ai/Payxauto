# -*- coding: utf-8 -*-
import os
import json
import threading
import io
import qrcode
import requests
import asyncio
from flask import Flask
from telegram import Update, MessageEntity, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    ApplicationBuilder, CommandHandler, MessageHandler,
    CallbackQueryHandler, ContextTypes, filters
)

# ================== CONFIG ==================
BOT_TOKEN = os.getenv("BOT_TOKEN") # Render env variable me daal dena
PORT = int(os.getenv("PORT", 10000))
DATA_FILE = "bot_data.json"

# Payment API Config
API_URL = "https://mdxm85djgi.apps.bot-hosting.cloud"
API_KEY = "gwx_wsZ0TD4m-lT7tMItKm4EVcP_8SdYNpTI"

# Aapki UPI ID
UPI_ID = "ishan-xdd@fam"
HOLDER_NAME = "ISHAN XD"

# ================== PREMIUM EMOJIS & FONTS ==================
EMOJI = {
    "premium": "💎", "deal": "💰", "rate": "📈", "fee": "💵",
    "total": "✅", "chart": "📊", "calculator": "🧩", "welcome": "🚀",
    "user": "👤", "id": "🆔", "admin": "👑", "status": "🏆",
    "warning": "🔴", "online": "🟢", "pointer": "👉",
    "transaction": "🛍", "error": "❌", "escrow": "💼",
}
CUSTOM_ID = {
    "premium": "5427168083074628963", "deal": "4958926882994127612",
    "rate": "5244837092042750681", "fee": "4956601935592424315",
    "total": "6087133294648890399", "chart": "5870930636742595124",
    "calculator": "4958903389523018769", "welcome": "6309917577619445523",
    "user": "5870994129244131212", "id": "5341715473882955310",
    "admin": "6089003761496232797", "status": "5413566144986503832",
    "warning": "5411225014148014586", "online": "5416081784641168838",
    "pointer": "5416117059207572332", "transaction": "6086778246882399112",
    "error": "5210952531676504517", "escrow": "6089140105233044310",
}

def style(text: str) -> str:
    out = []
    for ch in text:
        if 'A' <= ch <= 'Z':
            out.append(chr(0x1D608 + (ord(ch) - ord('A'))))
        elif 'a' <= ch <= 'z':
            out.append(chr(0x1D622 + (ord(ch) - ord('a'))))
        elif '0' <= ch <= '9':
            out.append(chr(0x1D7E2 + (ord(ch) - ord('0'))))
        else:
            out.append(ch)
    return "".join(out)

def u16len(s: str) -> int:
    return len(s.encode("utf-16-le")) // 2

def fmt(n: float) -> str:
    return str(int(n)) if n == int(n) else f"{n:.2f}"

# ================== DATA MANAGEMENT ==================
def load_data():
    if os.path.exists(DATA_FILE):
        with open(DATA_FILE) as f:
            d = json.load(f)
    else:
        d = {}
    d.setdefault("owner_id", None)
    d.setdefault("qr_generated", 0)
    d.setdefault("payments_received", 0)
    d.setdefault("total_amount_recieved", 0.0)
    d.setdefault("pending_payments", {}) # Tracks order_ids for verification
    return d

def save_data(d):
    with open(DATA_FILE, "w") as f:
        json.dump(d, f)

data = load_data()
pending = {} # User input state

def is_owner(uid):
    return data["owner_id"] is not None and uid == data["owner_id"]

# ================== MESSAGE BUILDER ==================
class Builder:
    def __init__(self):
        self.text = ""
        self.entities = []
        self.offset = 0

    def add(self, piece, emoji_key=None):
        if emoji_key:
            self.entities.append(MessageEntity(
                type=MessageEntity.CUSTOM_EMOJI,
                offset=self.offset, length=u16len(EMOJI[emoji_key]),
                custom_emoji_id=CUSTOM_ID[emoji_key]))
        self.text += piece
        self.offset += u16len(piece)
        return self

    def quote(self, start=0):
        self.entities.append(MessageEntity(
            type=MessageEntity.BLOCKQUOTE, offset=start, length=self.offset - start))
        return self

# ================== PAYMENT VERIFICATION ==================
async def verify_payment(order_id, amount, message_obj, user_id):
    """Payment verify karne ke liye background task"""
    headers = {"X-API-Key": API_KEY}
    attempts = 0
    max_attempts = 60 # 60 * 3 sec = 3 minute tak check karega

    while attempts < max_attempts:
        try:
            # API se verify status check
            response = requests.get(f"{API_URL}/api/verify/{order_id}", headers=headers, timeout=10)
            if response.status_code == 200:
                res_json = response.json()
                status = res_json.get("status")
                if status == "success" or status == "paid":
                    # Update DB
                    data["payments_received"] += 1
                    data["total_amount_recieved"] += amount
                    if order_id in data["pending_payments"]:
                        del data["pending_payments"][order_id]
                    save_data(data)

                    b = Builder()
                    b.add(EMOJI["total"], "total").add(" " + style("Payment Verified") + "\n\n")
                    b.add(EMOJI["deal"], "deal").add(f" {style('Amount')} : \u20b9{style(fmt(amount))}\n\n")
                    b.add(EMOJI["status"], "status").add(" " + style("Thank you for your payment!"))
                    b.quote()

                    await message_obj.edit_text(b.text, entities=b.entities)
                    return

            elif response.status_code == 404 or response.status_code == 400:
                # Server bola ki abhi payment nahi aayi, wait karo
                pass
        except Exception as e:
            print(f"Verify error: {e}")

        attempts += 1
        await asyncio.sleep(3)

    # Timeout
    b = Builder()
    b.add(EMOJI["error"], "error").add(" " + style("Payment not received or verified yet."))
    b.quote()
    await message_obj.edit_text(b.text, entities=b.entities)

# ================== BOT HANDLERS ==================
async def start_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if data["owner_id"] is None:
        data["owner_id"] = uid
        save_data(data)

    b = Builder()
    b.add(EMOJI["welcome"], "welcome").add(" " + style("Welcome To Rizz Fee Bot") + "\n\n")
    b.add(EMOJI["calculator"], "calculator").add(" " + style("Use /fee <amount> to check charges"))
    b.quote()

    kb = InlineKeyboardMarkup([[InlineKeyboardButton(style("Pay to Coding Expert"), callback_data="pay_now")]])
    await update.message.reply_text(b.text, entities=b.entities, reply_markup=kb)

async def pay_cb(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    q = update.callback_query
    await q.answer()
    pending[q.from_user.id] = "waiting_amount"

    b = Builder()
    b.add(EMOJI["pointer"], "pointer").add(" " + style("Enter Amount") + "\n\n")
    b.add(EMOJI["warning"], "warning").add(" " + style("Minimum amount is ₹10"))
    b.quote()
    await q.edit_message_text(b.text, entities=b.entities)

async def amount_handler(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if uid not in pending or pending[uid] != "waiting_amount":
        return

    text = (update.message.text or "").strip()
    try:
        amount = float(text)
        if amount < 10: raise ValueError
    except ValueError:
        b = Builder()
        b.add(EMOJI["error"], "error").add(" " + style("Invalid amount. Minimum ₹10"))
        b.quote()
        await update.message.reply_text(b.text, entities=b.entities)
        return

    pending[uid] = None

    # UPI QR Generation
    upi_link = f"upi://pay?pa={UPI_ID}&pn={HOLDER_NAME.replace(' ', '%20')}&am={amount:.2f}&cu=INR"
    img = qrcode.make(upi_link)
    bio = io.BytesIO()
    img.save(bio, "PNG")
    bio.seek(0)

    # Order ID generate karke server par POST request bhejni hai
    order_id = f"ORD{uid}{int(amount)}"
    try:
        requests.post(f"{API_URL}/api/order", headers={"X-API-Key": API_KEY}, json={"order_id": order_id, "amount": amount})
    except: pass

    data["pending_payments"][order_id] = amount
    data["qr_generated"] += 1
    save_data(data)

    b = Builder()
    b.add(EMOJI["premium"], "premium").add(" " + style("RIZZ ESCROW PAYMENT") + "\n\n")
    b.add(EMOJI["deal"], "deal").add(f" {style('Amount')} : \u20b9{style(fmt(amount))}\n\n")
    b.add(EMOJI["id"], "id").add(f" {style('UPI ID')} : {UPI_ID}\n\n")
    b.add(EMOJI["online"], "online").add(" " + style("Waiting for payment...") + "\n\n")
    b.add(EMOJI["total"], "total").add(" " + style("Payment will verify automatically"))
    b.quote()

    msg = await update.message.reply_photo(photo=bio, caption=b.text, caption_entities=b.entities)

    # Verify Task start karein
    asyncio.create_task(verify_payment(order_id, amount, msg, uid))

async def owner_cmd(update: Update, ctx: ContextTypes.DEFAULT_TYPE):
    uid = update.effective_user.id
    if not is_owner(uid):
        await update.message.reply_text(style("Only the owner can access this panel."))
        return

    b = Builder()
    b.add(EMOJI["admin"], "admin").add(" " + style("Owner Panel") + "\n\n")
    b.add(EMOJI["chart"], "chart").add(f" {style('QRs Generated')} : {style(str(data['qr_generated']))}\n\n")
    b.add(EMOJI["total"], "total").add(f" {style('Successful Payments')} : {style(str(data['payments_received']))}\n\n")
    b.add(EMOJI["deal"], "deal").add(f" {style('Total Amount')} : \u20b9{style(fmt(data['total_amount_recieved']))}")
    b.quote()

    await update.message.reply_text(b.text, entities=b.entities)

# ================== FLASK WEB SERVER ==================
web = Flask(__name__)

@web.get("/health")
def health():
    return {"status": "ok"}

def run_flask():
    web.run(host="0.0.0.0", port=PORT)

# ================== MAIN ==================
def main():
    # Start Flask thread
    threading.Thread(target=run_flask, daemon=True).start()

    app = ApplicationBuilder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start_cmd))
    app.add_handler(CommandHandler("owner", owner_cmd))
    app.add_handler(CallbackQueryHandler(pay_cb, pattern="^pay_now$"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, amount_handler))

    print("Bot started successfully...")
    app.run_polling(drop_pending_updates=True)

if __name__ == "__main__":
    main()
