
import os
import sqlite3
import html
from datetime import time
from zoneinfo import ZoneInfo

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    ContextTypes,
)

TOKEN = os.environ["BOT_TOKEN"]
DB = os.environ.get("DB_PATH", "attendance.db")
TZ = ZoneInfo("Europe/Paris")


def connect():
    return sqlite3.connect(DB)


def setup():
    with connect() as db:
        db.execute("""
            CREATE TABLE IF NOT EXISTS students (
                chat_id INTEGER,
                user_id INTEGER,
                name TEXT,
                status TEXT,
                read_done INTEGER DEFAULT 0,
                PRIMARY KEY (chat_id, user_id)
            )
        """)
        db.execute("""
            CREATE TABLE IF NOT EXISTS groups_data (
                chat_id INTEGER PRIMARY KEY,
                message_id INTEGER
            )
        """)


def keyboard():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅📖 حاضرة", callback_data="present"),
            InlineKeyboardButton("🎧 مستمعة", callback_data="listener"),
        ],
        [
            InlineKeyboardButton("📩 معتذرة", callback_data="excused"),
            InlineKeyboardButton("📖 قرأت", callback_data="read"),
        ],
    ])


def make_text(chat_id):
    with connect() as db:
        rows = db.execute(
            "SELECT name, status, read_done FROM students WHERE chat_id=?",
            (chat_id,),
        ).fetchall()

    present = []
    listeners = []
    excused = []

    for name, status, read_done in rows:
        safe_name = html.escape(name)
        if status == "present":
            mark = "📖✅" if read_done else "📖"
            present.append(f"🌹 {safe_name} {mark}")
        elif status == "listener":
            listeners.append(f"🌹 {safe_name} 🎧")
        elif status == "excused":
            excused.append(f"🌹 {safe_name} 📩")

    def section(title, names):
        return title + "\n" + ("\n".join(names) if names else "—")

    return (
        "قائمة الحضور وتصحيح التلاوة\n\n"
        + section("💕💕 الحاضرات 💕💕", present)
        + "\n\n"
        + section("🎧 المستمعات 🎧", listeners)
        + "\n\n"
        + section("📩 المعتذرات 📩", excused)
        + "\n\nنبدأ من الوجه\n"
        + "طيب الله الأنفاس بطيب الجنة 💕"
    )


async def publish(application, chat_id):
    with connect() as db:
        db.execute("DELETE FROM students WHERE chat_id=?", (chat_id,))

    message = await application.bot.send_message(
        chat_id=chat_id,
        text=make_text(chat_id),
        reply_markup=keyboard(),
    )

    with connect() as db:
        db.execute("""
            INSERT OR REPLACE INTO groups_data (chat_id, message_id)
            VALUES (?, ?)
        """, (chat_id, message.message_id))


async def setgroup(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    user = update.effective_user

    if chat.type == "private":
        await update.message.reply_text(
            "أرسلي الأمر /setgroup داخل مجموعة الحلقة."
        )
        return

    member = await context.bot.get_chat_member(chat.id, user.id)
    if member.status not in ("administrator", "creator"):
        await update.message.reply_text("هذا الأمر خاص بمشرفات المجموعة.")
        return

    with connect() as db:
        db.execute("""
            INSERT OR REPLACE INTO groups_data (chat_id, message_id)
            VALUES (?, NULL)
        """, (chat.id,))

    await publish(context.application, chat.id)
    await update.message.reply_text("تم إعداد قائمة الحضور بنجاح 🌷")


async def button_click(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    user = query.from_user
    chat_id = query.message.chat_id
    action = query.data

    with connect() as db:
        row = db.execute(
            "SELECT status, read_done FROM students WHERE chat_id=? AND user_id=?",
            (chat_id, user.id),
        ).fetchone()

        if action == "read":
            if not row or row[0] != "present":
                await query.answer(
                    "اختاري حاضرة أولاً 🌷",
                    show_alert=True,
                )
                return
     
            db.execute("""
                UPDATE students SET read_done=1
                WHERE chat_id=? AND user_id=?
            """, (chat_id, user.id))

        elif action in ("present", "listener", "excused"):
            name = " ".join(
                part for part in [user.first_name, user.last_name] if part
            )
            db.execute("""
                INSERT INTO students (chat_id, user_id, name, status, read_done)
                VALUES (?, ?, ?, ?, 0)
                ON CONFLICT(chat_id, user_id)
                DO UPDATE SET name=excluded.name,
                              status=excluded.status,
                              read_done=0
            """, (chat_id, user.id, name, action))

    await query.edit_message_text(
        text=make_text(chat_id),
        reply_markup=keyboard(),
    )


async def weekly_list(context: ContextTypes.DEFAULT_TYPE):
    with connect() as db:
        groups = db.execute(
            "SELECT chat_id FROM groups_data"
        ).fetchall()

    for (chat_id,) in groups:
        try:
            await publish(context.application, chat_id)
        except Exception as error:
            print(f"Could not publish to {chat_id}: {error}")


def main():
    setup()

    app = Application.builder().token(TOKEN).build()
    app.add_handler(CommandHandler("setgroup", setgroup))
    app.add_handler(CallbackQueryHandler(button_click))

    app.job_queue.run_daily(
        weekly_list,
        time=time(hour=9, minute=30, tzinfo=TZ),
        days=(2,),
        name="weekly_attendance",
    )

    app.run_polling()


if __name__ == "__main__":
    main()

