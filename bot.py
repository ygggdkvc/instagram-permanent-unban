import asyncio
import logging
import os
import re
from html import escape

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import (
    Message,
    CallbackQuery,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from playwright.async_api import async_playwright

from database import (
    init_db,
    add_user,
    get_user,
    set_user_status,
    create_case,
    get_case,
    get_user_open_case,
    list_open_cases,
    update_case,
    get_stats,
    add_case_update,
    get_case_updates,
)


# =========================
# CONFIGURATION
# =========================

BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))

SUPPORT_INFO_URL = os.getenv(
    "SUPPORT_INFO_URL",
    "https://help.instagram.com/"
)

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN is missing.")

if not ADMIN_ID:
    raise RuntimeError("ADMIN_ID is missing.")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

log = logging.getLogger(__name__)

bot = Bot(
    token=BOT_TOKEN,
    default=DefaultBotProperties(parse_mode=ParseMode.HTML)
)

dp = Dispatcher(storage=MemoryStorage())
user_message_waiting = {}
admin_reply_waiting = {}
admin_status_reason_waiting = {}

# =========================
# CASE STATUSES
# =========================

STATUS_AR = {
    "pending_approval": "بانتظار موافقة المدير",
    "submitted": "تمت الموافقة على الطلب",
    "reviewing": "قيد المراجعة",
    "official_followup": "متابعة القنوات الرسمية",
    "needs_user": "نحتاج معلومات من المستخدم",
    "restored": "تمت استعادة الحساب",
    "closed": "مغلقة",
    "rejected": "مرفوضة",
}


# =========================
# USER STATES
# =========================

class CaseForm(StatesGroup):
    waiting_username = State()


# =========================
# KEYBOARDS
# =========================

def main_keyboard():
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="➕ تقديم طلب جديد",
                    callback_data="new_case"
                )
            ],
            [
                InlineKeyboardButton(
                    text="📁 قضيتي",
                    callback_data="my_case"
                )
            ],
            [
                InlineKeyboardButton(
                    text="ℹ️ معلومات الدعم",
                    callback_data="info"
                )
            ],
        ]
    )


def user_support_keyboard(case_id):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="🌐 الانتقال إلى مساعدة إنستغرام",
                    url="https://help.instagram.com/"
                )
            ],
            [
                InlineKeyboardButton(
                    text="✅ أرسلت طلب الدعم",
                    callback_data=f"support_sent:{case_id}"
                )
            ],
            [
                InlineKeyboardButton(
                    text="🔎 فحص صفحة المساعدة",
                    callback_data=f"supportcheck:{case_id}"
                )
            ],
            [
                InlineKeyboardButton(
                    text="📜 سجل مراسلات قضيتي",
                    callback_data=f"user_history:{case_id}"
                )
            ],
            [
                InlineKeyboardButton(
                    text="✉️ إرسال رسالة إلى الإدارة",
                    callback_data=f"user_message:{case_id}"
                )
            ]
        ]
    )


def admin_user_keyboard(user_id):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ قبول المستخدم",
                    callback_data=f"approve:{user_id}"
                ),
                InlineKeyboardButton(
                    text="❌ رفض المستخدم",
                    callback_data=f"reject:{user_id}"
                ),
            ]
        ]
    )


def admin_case_keyboard(case_id):
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="✅ الموافقة على الطلب",
                    callback_data=f"caseapprove:{case_id}"
                ),
                InlineKeyboardButton(
                    text="❌ رفض الطلب",
                    callback_data=f"casereject:{case_id}"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🔄 قيد المراجعة",
                    callback_data=f"status_reason:{case_id}:reviewing"
                ),
                InlineKeyboardButton(
                    text="📨 متابعة رسمية",
                    callback_data=f"status_reason:{case_id}:official_followup"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="📝 نحتاج معلومات",
                    callback_data=f"status_reason:{case_id}:needs_user"
                ),
                InlineKeyboardButton(
                    text="✅ تمت الاستعادة",
                    callback_data=f"status_reason:{case_id}:restored"
                ),
            ],
            [
                InlineKeyboardButton(
                    text="🔒 إغلاق القضية",
                    callback_data=f"status_reason:{case_id}:closed"
                )
            ],
        ]
    )


# =========================
# START COMMAND
# =========================

@dp.message(CommandStart())
async def start_handler(message: Message):
    user_id = message.from_user.id

    username = message.from_user.username or str(user_id)

    await add_user(user_id, username)

    user = await get_user(user_id)

    if user["status"] == "pending":
        await message.answer(
            "👋 أهلاً بك.\n\n"
            "تم تسجيل طلب انضمامك.\n"
            "يرجى انتظار موافقة المدير قبل استخدام خدمات البوت."
        )

        try:
            await bot.send_message(
                ADMIN_ID,
                "👤 مستخدم جديد يطلب الانضمام:\n\n"
                f"الاسم: {escape(message.from_user.full_name)}\n"
                f"المعرف: <code>{user_id}</code>\n"
                f"Username: @{escape(username)}",
                reply_markup=admin_user_keyboard(user_id)
            )
        except Exception:
            log.exception("ADMIN_NEW_USER_NOTIFICATION_FAILED")

        return

    if user["status"] == "rejected":
        await message.answer(
            "❌ لم تتم الموافقة على انضمامك إلى البوت."
        )
        return

    await message.answer(
        "مرحباً بك في بوت متابعة طلبات حسابات إنستغرام.\n\n"
        "اختر الخدمة التي تريدها:",
        reply_markup=main_keyboard()
    )


# =========================
# ADMIN USER APPROVAL
# =========================

@dp.callback_query(F.data.startswith("approve:"))
async def approve_user(callback: CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("غير مصرح لك.", show_alert=True)
        return

    user_id = int(callback.data.split(":")[1])

    user = await get_user(user_id)

    if not user or user["status"] != "pending":
        await callback.answer(
            "هذا المستخدم تمت معالجة طلبه مسبقاً.",
            show_alert=True
        )
        return

    await set_user_status(user_id, "approved")

    await callback.message.edit_text(
        f"✅ تمت الموافقة على المستخدم:\n"
        f"<code>{user_id}</code>"
    )

    try:
        await bot.send_message(
            user_id,
            "✅ تمت الموافقة على انضمامك.\n\n"
            "يمكنك الآن استخدام خدمات البوت.",
            reply_markup=main_keyboard()
        )
    except Exception:
        log.exception("USER_APPROVAL_NOTIFICATION_FAILED")

    await callback.answer("تمت الموافقة")


@dp.callback_query(F.data.startswith("reject:"))
async def reject_user(callback: CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("غير مصرح لك.", show_alert=True)
        return

    user_id = int(callback.data.split(":")[1])

    user = await get_user(user_id)

    if not user or user["status"] != "pending":
        await callback.answer(
            "هذا المستخدم تمت معالجة طلبه مسبقاً.",
            show_alert=True
        )
        return

    await set_user_status(user_id, "rejected")

    await callback.message.edit_text(
        f"❌ تم رفض المستخدم:\n"
        f"<code>{user_id}</code>"
    )

    try:
        await bot.send_message(
            user_id,
            "❌ لم تتم الموافقة على انضمامك إلى البوت."
        )
    except Exception:
        log.exception("USER_REJECTION_NOTIFICATION_FAILED")

    await callback.answer("تم الرفض")


# =========================
# NEW CASE
# =========================

@dp.callback_query(F.data == "my_case")
async def my_case_handler(callback: CallbackQuery):
    user = await get_user(callback.from_user.id)

    if not user or user["status"] != "approved":
        await callback.answer(
            "يجب موافقة المدير أولاً.",
            show_alert=True
        )
        return

    case = await get_user_open_case(
        callback.from_user.id
    )

    if not case:
        await callback.message.answer(
            "ليس لديك طلب مفتوح حالياً."
        )
        await callback.answer()
        return

    await callback.message.answer(
        f"📁 معلومات قضيتك\n\n"
        f"رقم القضية: #{case['id']}\n"
        f"الحساب: @{escape(case['username'])}\n"
        f"الحالة: {STATUS_AR.get(case['status'], case['status'])}\n"
        f"تاريخ الإنشاء: {case['created_at']}\n"
        f"آخر تحديث: {case['updated_at']}",
        reply_markup=user_support_keyboard(case["id"])
    )

    await callback.answer()


@dp.message(CaseForm.waiting_username)
async def receive_case_username(
    message: Message,
    state: FSMContext
):
    user = await get_user(message.from_user.id)

    if not user or user["status"] != "approved":
        await state.clear()
        await message.answer(
            "غير مصرح لك باستخدام هذه الخدمة."
        )
        return

    username = message.text.strip().lstrip("@") if message.text else ""

    if not re.fullmatch(r"[A-Za-z0-9._]{1,30}", username):
        await message.answer(
            "❌ اسم المستخدم غير صالح.\n"
            "أرسل اسم مستخدم إنستغرام فقط."
        )
        return

    existing_case = await get_user_open_case(
        message.from_user.id
    )

    if existing_case:
        await state.clear()
        await message.answer(
            f"لديك قضية مفتوحة بالفعل رقم #{existing_case['id']}."
        )
        return

    case_id = await create_case(
        message.from_user.id,
        username
    )

    await state.clear()

    await message.answer(
        "✅ تم تسجيل طلبك بنجاح.\n\n"
        f"رقم الطلب: #{case_id}\n"
        "الحالة: بانتظار موافقة المدير.\n\n"
        "لن يتم تنفيذ أي متابعة قبل موافقة المدير."
    )

    try:
        await bot.send_message(
            ADMIN_ID,
            "📥 طلب جديد يحتاج موافقتك:\n\n"
            f"رقم الطلب: #{case_id}\n"
            f"المستخدم: <code>{message.from_user.id}</code>\n"
            f"حساب إنستغرام: @{escape(username)}\n"
            "الحالة: بانتظار الموافقة.",
            reply_markup=admin_case_keyboard(case_id)
        )
    except Exception:
        log.exception("ADMIN_NEW_CASE_NOTIFICATION_FAILED")


# =========================
# ADMIN CASE APPROVAL
# =========================

@dp.callback_query(F.data.startswith("caseapprove:"))
async def approve_case_submission(callback: CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("غير مصرح.", show_alert=True)
        return

    case_id = int(callback.data.split(":")[1])

    case = await get_case(case_id)

    if not case or case["status"] != "pending_approval":
        await callback.answer(
            "الطلب غير موجود أو تمت معالجته مسبقاً.",
            show_alert=True
        )
        return

    await update_case(case_id, "submitted")

    case = await get_case(case_id)

    await callback.message.edit_text(
        f"✅ تمت الموافقة على الطلب #{case_id}\n"
        f"المستخدم: <code>{case['telegram_id']}</code>\n"
        f"الحساب: @{escape(case['username'])}\n"
        "الحالة: تمت الموافقة."
    )

    try:
        await bot.send_message(
            case["telegram_id"],
            f"✅ وافق المدير على طلبك رقم #{case_id}.\n\n"
            "يمكنك الآن فحص صفحة المساعدة الرسمية.",
            reply_markup=user_support_keyboard(case_id)
        )
    except Exception:
        log.exception("CASE_APPROVAL_NOTIFICATION_FAILED")

    await callback.answer("تمت الموافقة على الطلب")


# =========================
# ADMIN CASE REJECTION
# =========================

@dp.callback_query(F.data.startswith("casereject:"))
async def reject_case_submission(callback: CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("غير مصرح.", show_alert=True)
        return

    case_id = int(callback.data.split(":")[1])

    case = await get_case(case_id)

    if not case or case["status"] != "pending_approval":
        await callback.answer(
            "الطلب غير موجود أو تمت معالجته.",
            show_alert=True
        )
        return

    await update_case(case_id, "rejected")

    await callback.message.edit_text(
        f"❌ تم رفض الطلب #{case_id}\n"
        f"المستخدم: <code>{case['telegram_id']}</code>\n"
        f"الحساب: @{escape(case['username'])}"
    )

    try:
        await bot.send_message(
            case["telegram_id"],
            f"❌ لم تتم الموافقة على طلبك رقم #{case_id}."
        )
    except Exception:
        log.exception("CASE_REJECTION_NOTIFICATION_FAILED")

    await callback.answer("تم رفض الطلب")


# =========================
# CHANGE CASE STATUS
# =========================

@dp.callback_query(F.data.startswith("status:"))
async def change_status(callback: CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("غير مصرح.", show_alert=True)
        return

    _, case_id_s, status = callback.data.split(":")
    case_id = int(case_id_s)

    if status not in STATUS_AR:
        await callback.answer("حالة غير معروفة.", show_alert=True)
        return

    current_case = await get_case(case_id)

    if not current_case or current_case["status"] in (
        "pending_approval",
        "rejected"
    ):
        await callback.answer(
            "يجب الموافقة على الطلب أولاً.",
            show_alert=True
        )
        return

    await update_case(case_id, status)
    case = await get_case(case_id)

    status_message = f"تم تغيير حالة القضية إلى: {STATUS_AR[status]}"

    await add_case_update(
        case_id,
        ADMIN_ID,
        "admin",
        status_message,
        update_type="status_update"
    )

    await callback.message.edit_reply_markup(
        reply_markup=admin_case_keyboard(case_id)
    )

    try:
        await bot.send_message(
            case["telegram_id"],
            f"🔔 تحديث القضية #{case_id}\n\n"
            f"الحالة الجديدة: <b>{STATUS_AR[status]}</b>"
        )
    except Exception:
        log.exception("CASE_STATUS_NOTIFICATION_FAILED")

    await callback.answer("تم تحديث الحالة")


# =========================
# USER CASE STATUS
# =========================

@dp.callback_query(F.data == "my_case")
async def my_case_handler(callback: CallbackQuery):
    user = await get_user(callback.from_user.id)

    if not user or user["status"] != "approved":
        await callback.answer(
            "يجب موافقة المدير أولاً.",
            show_alert=True
        )
        return

    case = await get_user_open_case(
        callback.from_user.id
    )

    if not case:
        await callback.message.answer(
            "ليس لديك طلب مفتوح حالياً."
        )
        await callback.answer()
        return

    await callback.message.answer(
        f"📁 معلومات قضيتك\n\n"
        f"رقم القضية: #{case['id']}\n"
        f"الحساب: @{escape(case['username'])}\n"
        f"الحالة: {STATUS_AR.get(case['status'], case['status'])}\n"
        f"تاريخ الإنشاء: {case['created_at']}\n"
        f"آخر تحديث: {case['updated_at']}"
    )

    await callback.answer()


# =========================
# SUPPORT INFORMATION
# =========================

@dp.callback_query(F.data == "info")
async def info_handler(callback: CallbackQuery):
    user = await get_user(callback.from_user.id)

    if not user or user["status"] != "approved":
        await callback.answer(
            "يجب موافقة المدير أولاً.",
            show_alert=True
        )
        return

    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="فتح مركز مساعدة إنستغرام",
                    url=SUPPORT_INFO_URL
                )
            ]
        ]
    )

    await callback.message.answer(
        "ℹ️ معلومات الدعم\n\n"
        "يمكنك زيارة مركز مساعدة إنستغرام الرسمي.\n\n"
        "ملاحظة: فتح صفحة المساعدة لا يعني فتح قضية لدى Meta، "
        "ولا يضمن الوصول إلى موظف دعم بشري.",
        reply_markup=keyboard
    )

    await callback.answer()


# =========================
# USER SUPPORT PAGE CHECK
# =========================

@dp.callback_query(F.data.startswith("supportcheck:"))
async def user_support_check(callback: CallbackQuery):
    case_id = int(callback.data.split(":")[1])

    case = await get_case(case_id)

    if not case or case["telegram_id"] != callback.from_user.id:
        await callback.answer(
            "غير مصرح لك.",
            show_alert=True
        )
        return

    if case["status"] not in (
        "submitted",
        "reviewing",
        "official_followup"
    ):
        await callback.answer(
            "يجب موافقة المدير أولاً.",
            show_alert=True
        )
        return

    await callback.answer()

    await callback.message.answer(
        "⏳ جارٍ فحص صفحة المساعدة الرسمية..."
    )

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(
                headless=True
            )

            try:
                page = await browser.new_page()

                response = await page.goto(
                    "https://help.instagram.com/",
                    wait_until="domcontentloaded",
                    timeout=60000
                )

                status = (
                    response.status
                    if response
                    else "غير معروف"
                )

                await callback.message.answer(
                    "✅ انتهى فحص صفحة المساعدة الرسمية.\n\n"
                    f"HTTP Status: {status}\n"
                    f"العنوان: {escape(page.url)}\n\n"
                    "هذا فحص للصفحة العامة فقط، "
                    "ولا يفتح قضية لدى Meta أو يتواصل مع موظف دعم."
                )

            finally:
                await browser.close()

    except Exception as e:
        log.exception("USER_SUPPORT_CHECK_FAILED")

        await callback.message.answer(
            "❌ تعذر فحص صفحة المساعدة.\n"
            f"{escape(str(e)[:400])}"
        )


# =========================
# ADMIN CASES COMMAND
# =========================

@dp.message(Command("cases"))
async def admin_cases(message: Message):
    if message.from_user.id != ADMIN_ID:
        return

    cases = await list_open_cases()

    if not cases:
        await message.answer(
            "لا توجد قضايا مفتوحة."
        )
        return

    for case in cases[:20]:
        await message.answer(
            f"📁 القضية #{case['id']}\n"
            f"الحساب: @{escape(case['username'])}\n"
            f"الحالة: {STATUS_AR.get(case['status'], case['status'])}\n"
            f"المستخدم: <code>{case['telegram_id']}</code>\n"
            f"آخر تحديث: {case['updated_at']}",
            reply_markup=admin_case_keyboard(case["id"])
        )


# =========================
# ADMIN STATISTICS
# =========================

@dp.message(Command("stats"))
async def admin_stats(message: Message):
    if message.from_user.id != ADMIN_ID:
        return

    stats = await get_stats()

    await message.answer(
        "📊 إحصائيات البوت\n\n"
        f"👥 عدد المستخدمين: {stats['users']}\n"
        f"📁 إجمالي القضايا: {stats['cases']}\n"
        f"🔄 القضايا المفتوحة: {stats['open_cases']}\n"
        f"✅ الحسابات المستعادة: {stats['restored']}"
    )


# =========================
# ADMIN SUPPORT TEST
# =========================

@dp.message(Command("support_test"))
async def support_test(message: Message):
    if message.from_user.id != ADMIN_ID:
        return

    await message.answer(
        "⏳ جارٍ اختبار الوصول إلى صفحة مساعدة إنستغرام..."
    )

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(
                headless=True
            )

            try:
                page = await browser.new_page()

                response = await page.goto(
                    "https://help.instagram.com/",
                    wait_until="domcontentloaded",
                    timeout=60000
                )

                status = (
                    response.status
                    if response
                    else "غير معروف"
                )

                await message.answer(
                    "✅ انتهى اختبار صفحة المساعدة.\n\n"
                    f"HTTP Status: {status}\n"
                    f"العنوان: {escape(page.url)}\n\n"
                    "ملاحظة: هذا اختبار وصول للصفحة العامة، "
                    "وليس فتح قضية لدى Meta."
                )

            finally:
                await browser.close()

    except Exception as e:
        log.exception("SUPPORT_TEST_FAILED")

        await message.answer(
            "❌ فشل اختبار صفحة المساعدة.\n"
            f"{escape(str(e)[:400])}"
        )


# =========================
# ADMIN REPLY
# =========================

@dp.message(Command("reply"))
async def admin_reply(message: Message):
    if message.from_user.id != ADMIN_ID:
        return

    parts = message.text.split(maxsplit=2)

    if len(parts) < 3:
        await message.answer(
            "طريقة الاستخدام:\n"
            "<code>/reply USER_ID الرسالة</code>"
        )
        return

    try:
        user_id = int(parts[1])
    except ValueError:
        await message.answer(
            "❌ رقم المستخدم غير صحيح."
        )
        return

    reply_text = parts[2]

    try:
        await bot.send_message(
            user_id,
            "📩 رسالة من إدارة البوت:\n\n"
            f"{escape(reply_text)}"
        )

        await message.answer(
            "✅ تم إرسال الرسالة."
        )

    except Exception as e:
        log.exception("ADMIN_REPLY_FAILED")

        await message.answer(
            "❌ تعذر إرسال الرسالة.\n"
            f"{escape(str(e)[:300])}"
        )

# =========================
# CASE FOLLOW-UP COMMANDS
# =========================

@dp.message(Command("note"))
async def admin_case_note(message: Message):
    if message.from_user.id != ADMIN_ID:
        return

    parts = message.text.split(maxsplit=2)

    if len(parts) < 3:
        await message.answer(
            "طريقة الاستخدام:\n"
            "/note رقم_القضية الملاحظة"
        )
        return

    try:
        case_id = int(parts[1])
    except ValueError:
        await message.answer("رقم القضية غير صحيح.")
        return

    case = await get_case(case_id)

    if not case:
        await message.answer("القضية غير موجودة.")
        return

    note = parts[2]

    await add_case_update(
        case_id,
        message.from_user.id,
        "admin",
        note,
        "internal_note"
    )

    await message.answer(
        f"✅ تمت إضافة ملاحظة داخلية للقضية #{case_id}."
    )


@dp.message(Command("send"))
async def admin_case_send(message: Message):
    if message.from_user.id != ADMIN_ID:
        return

    parts = message.text.split(maxsplit=2)

    if len(parts) < 3:
        await message.answer(
            "طريقة الاستخدام:\n"
            "/send رقم_القضية الرسالة"
        )
        return

    try:
        case_id = int(parts[1])
    except ValueError:
        await message.answer("رقم القضية غير صحيح.")
        return

    case = await get_case(case_id)

    if not case:
        await message.answer("القضية غير موجودة.")
        return

    text_to_send = parts[2]

    try:
        await bot.send_message(
            case["telegram_id"],
            "📩 رسالة من إدارة متابعة قضيتك:\n\n"
            f"{escape(text_to_send)}"
        )

        await add_case_update(
            case_id,
            message.from_user.id,
            "admin",
            text_to_send,
            "outgoing_message"
        )

        await message.answer(
            f"✅ تم إرسال الرسالة وتسجيلها في القضية #{case_id}."
        )

    except Exception:
        log.exception("CASE_MESSAGE_SEND_FAILED")

        await message.answer(
            "❌ تعذر إرسال الرسالة للمستخدم."
        )


@dp.message(Command("history"))
async def admin_case_history(message: Message):
    if message.from_user.id != ADMIN_ID:
        return

    parts = message.text.split(maxsplit=1)

    if len(parts) < 2:
        await message.answer(
            "طريقة الاستخدام:\n"
            "/history رقم_القضية"
        )
        return

    try:
        case_id = int(parts[1])
    except ValueError:
        await message.answer("رقم القضية غير صحيح.")
        return

    case = await get_case(case_id)

    if not case:
        await message.answer("القضية غير موجودة.")
        return

    updates = await get_case_updates(case_id)

    if not updates:
        await message.answer(
            f"لا توجد مراسلات مسجلة للقضية #{case_id}."
        )
        return

    for update in updates:
        role = (
            "المدير"
            if update["actor_role"] == "admin"
            else "المستخدم"
        )

        kind = {
            "internal_note": "ملاحظة داخلية",
            "outgoing_message": "رسالة صادرة",
            "user_reply": "رد المستخدم",
        }.get(update["update_type"], "تحديث")

        await message.answer(
            f"📁 القضية #{case_id}\n"
            f"النوع: {kind}\n"
            f"المرسل: {role}\n"
            f"التاريخ: {update['created_at']}\n\n"
            f"{escape(update['message'])}"
        )


@dp.message(Command("report"))
async def user_case_report(message: Message):
    parts = message.text.split(maxsplit=2)

    if len(parts) < 3:
        await message.answer(
            "طريقة الاستخدام:\n"
            "/report رقم_القضية نص_الرد\n\n"
            "استخدم هذا الأمر لإرسال رد وصلك من دعم إنستغرام."
        )
        return

    try:
        case_id = int(parts[1])
    except ValueError:
        await message.answer("رقم القضية غير صحيح.")
        return

    case = await get_case(case_id)

    if not case or case["telegram_id"] != message.from_user.id:
        await message.answer("هذه القضية غير موجودة في حسابك.")
        return

    if case["status"] in ("pending_approval", "rejected"):
        await message.answer("لا يمكن تسجيل رد قبل موافقة المدير.")
        return

    reply_text = parts[2]

    await add_case_update(
        case_id,
        message.from_user.id,
        "user",
        reply_text,
        "user_reply"
    )

    try:
        await bot.send_message(
            ADMIN_ID,
            "📩 وصل رد جديد من المستخدم:\n\n"
            f"القضية: #{case_id}\n"
            f"الحساب: @{escape(case['username'])}\n"
            f"المستخدم: <code>{message.from_user.id}</code>\n\n"
            f"{escape(reply_text)}"
        )
    except Exception:
        log.exception("ADMIN_USER_REPLY_NOTIFICATION_FAILED")

    await message.answer(
        "✅ تم تسجيل ردك وإبلاغ المدير."
    )

@dp.callback_query(F.data.startswith("support_sent:"))
async def support_sent_handler(callback: CallbackQuery):
    case_id = int(callback.data.split(":")[1])

    case = await get_case(case_id)

    if not case or case["telegram_id"] != callback.from_user.id:
        await callback.answer(
            "غير مصرح لك.",
            show_alert=True
        )
        return

    if update.get("update_type") in (
    "outgoing_message",
    "user_reply",
    "official_submission",
    "status_update"
):
        await callback.answer(
            "يجب موافقة المدير أولاً.",
            show_alert=True
        )
        return

    updates = await get_case_updates(case_id)

    already_sent = any(
        update.get("update_type") == "official_submission"
        for update in updates
    )

    if already_sent:
        await callback.answer(
            "سبق تسجيل تأكيد إرسال الطلب.",
            show_alert=True
        )
        return

    timestamp = datetime.now(timezone.utc).strftime(
        "%Y-%m-%d %H:%M:%S UTC"
    )

    await add_case_update(
        case_id,
        callback.from_user.id,
        "user",
        f"أفاد المستخدم بأنه أرسل طلب الدعم الرسمي بتاريخ {timestamp}",
        update_type="official_submission"
    )

    await callback.answer("تم تسجيل تأكيد الإرسال.")

    await callback.message.answer(
        "✅ تم تسجيل تأكيدك بإرسال طلب الدعم.\n\n"
        "سيتم إبلاغ المدير ومتابعة القضية.\n"
        "ملاحظة: هذا التسجيل يعتمد على تأكيدك، "
        "ولا يعني أن Meta استلمت الطلب أو فتحت قضية."
    )

    try:
        await bot.send_message(
            ADMIN_ID,
            f"📨 تأكيد إرسال طلب دعم\n\n"
            f"رقم القضية: #{case_id}\n"
            f"معرّف المستخدم: {callback.from_user.id}\n"
            f"التاريخ: {timestamp}\n\n"
            "أفاد المستخدم بأنه أرسل الطلب بنفسه."
        )
    except Exception:
        log.exception("SUPPORT_SENT_NOTIFICATION_FAILED")
@dp.callback_query(F.data.startswith("user_history:"))
async def user_case_history(callback: CallbackQuery):
    case_id = int(callback.data.split(":")[1])
    case = await get_case(case_id)

    if not case or case["telegram_id"] != callback.from_user.id:
        await callback.answer("غير مصرح لك.", show_alert=True)
        return

    updates = await get_case_updates(case_id)

        visible_updates = [
        update for update in updates
        if update.get("update_type") in (
            "outgoing_message",
            "user_reply",
            "official_submission",
            "status_update"
        )
    ]

    await callback.answer()

    if not visible_updates:
        await callback.message.answer(
            f"لا توجد مراسلات مسجلة في القضية #{case_id}."
        )
        return

    for update in visible_updates:
kind = {
    "outgoing_message": "رسالة من الإدارة",
    "user_reply": "ردك",
    "official_submission": "تأكيد إرسال الطلب",
    "status_update": "تحديث حالة القضية"
}.get(update.get("update_type"), "تحديث")

        await callback.message.answer(
            f"📜 سجل القضية #{case_id}\n"
            f"النوع: {kind}\n"
            f"التاريخ: {escape(str(update.get('created_at', 'غير معروف')))}\n\n"
            f"{escape(str(update.get('message', '')))}"
        )
# =========================
# HELP COMMAND
# =========================

@dp.message(Command("help"))
async def help_handler(message: Message):
    user = await get_user(message.from_user.id)

    if not user or user["status"] != "approved":
        await message.answer(
            "يجب موافقة المدير على عضويتك أولاً."
        )
        return

    await message.answer(
        "📚 أوامر البوت:\n\n"
        "/start - القائمة الرئيسية\n"
        "/help - المساعدة\n\n"
        "يمكنك تقديم طلب جديد ومتابعة حالة قضيتك "
        "من خلال أزرار القائمة."
    )

@dp.callback_query(F.data.startswith("admin_reply:"))
async def start_admin_reply(callback: CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("غير مصرح لك.", show_alert=True)
        return

    parts = callback.data.split(":")
    case_id = int(parts[1])
    user_id = int(parts[2])

    case = await get_case(case_id)

    if not case or case["telegram_id"] != user_id:
        await callback.answer("القضية غير موجودة.", show_alert=True)
        return

    admin_reply_waiting[callback.from_user.id] = (case_id, user_id)

    await callback.answer()
    await callback.message.answer(
        f"↩️ اكتب ردك لصاحب القضية #{case_id} الآن."
    )


@dp.message(
    lambda message: message.from_user.id in admin_reply_waiting
    and bool(message.text)
)
async def receive_admin_reply(message: Message):
    if message.from_user.id != ADMIN_ID:
        return

    case_id, user_id = admin_reply_waiting.pop(message.from_user.id)
    reply_text = message.text.strip()

    if not reply_text:
        await message.answer("الرجاء كتابة رد نصي.")
        return

    case = await get_case(case_id)

    if not case or case["telegram_id"] != user_id:
        await message.answer("القضية غير موجودة.")
        return

    try:
        await bot.send_message(
            user_id,
            f"📩 رد من إدارة البوت بشأن قضيتك #{case_id}:\n\n"
            f"{escape(reply_text)}"
        )

        await add_case_update(
            case_id,
            ADMIN_ID,
            "admin",
            reply_text,
            update_type="outgoing_message"
        )

        await message.answer("✅ تم إرسال الرد وحفظه في سجل القضية.")

    except Exception:
        logging.exception("ADMIN_REPLY_FAILED")
        await message.answer("تعذر إرسال الرد. تحقق من إمكانية مراسلة المستخدم.")
@dp.callback_query(F.data.startswith("status_reason:"))
async def start_status_reason(callback: CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("غير مصرح لك.", show_alert=True)
        return

    _, case_id_s, status = callback.data.split(":")
    case_id = int(case_id_s)

    if status not in STATUS_AR:
        await callback.answer("حالة غير معروفة.", show_alert=True)
        return

    case = await get_case(case_id)

    if not case or case["status"] in ("pending_approval", "rejected"):
        await callback.answer("لا يمكن تغيير حالة هذه القضية.", show_alert=True)
        return

    admin_status_reason_waiting[callback.from_user.id] = (case_id, status)

    await callback.answer()
    await callback.message.answer(
        f"📝 اكتب سبب تغيير حالة القضية #{case_id} إلى:\n"
        f"{STATUS_AR[status]}"
    )


@dp.message(
    lambda message: message.from_user.id in admin_status_reason_waiting
    and bool(message.text)
)
async def receive_status_reason(message: Message):
    if message.from_user.id != ADMIN_ID:
        return

    case_id, status = admin_status_reason_waiting.pop(message.from_user.id)
    reason = message.text.strip()

    if not reason:
        await message.answer("الرجاء كتابة سبب واضح.")
        return

    case = await get_case(case_id)

    if not case or case["status"] in ("pending_approval", "rejected"):
        await message.answer("تعذر تحديث القضية.")
        return

    await update_case(case_id, status)

    status_message = (
        f"الحالة الجديدة: {STATUS_AR[status]}\n"
        f"سبب التغيير: {reason}"
    )

    await add_case_update(
        case_id,
        ADMIN_ID,
        "admin",
        status_message,
        update_type="status_update"
    )

    await bot.send_message(
        case["telegram_id"],
        f"🔔 تحديث القضية #{case_id}\n\n"
        f"الحالة الجديدة: <b>{STATUS_AR[status]}</b>\n\n"
        f"📝 السبب:\n{escape(reason)}"
    )

    await message.answer("✅ تم تحديث الحالة وإرسال السبب للمستخدم.")
# =========================
# MAIN
# =========================

@dp.callback_query(F.data.startswith("user_message:"))
async def start_user_message(callback: CallbackQuery):
    case_id = int(callback.data.split(":")[1])
    case = await get_case(case_id)

    if not case or case["telegram_id"] != callback.from_user.id:
        await callback.answer("غير مصرح لك.", show_alert=True)
        return

    user_message_waiting[callback.from_user.id] = case_id

    await callback.answer()
    await callback.message.answer(
        "✉️ أرسل رسالتك إلى الإدارة الآن."
    )


@dp.message(
    lambda message: message.from_user.id in user_message_waiting
    and bool(message.text)
)
async def receive_user_message(message: Message):
    case_id = user_message_waiting.pop(message.from_user.id)
    case = await get_case(case_id)

    if not case or case["telegram_id"] != message.from_user.id:
        await message.answer("تعذر العثور على قضيتك.")
        return

    user_text = message.text.strip()

    if not user_text:
        await message.answer("الرجاء إرسال رسالة نصية.")
        return

    await add_case_update(
        case_id,
        message.from_user.id,
        "user",
        user_text,
        update_type="user_reply"
    )

    try:
        await bot.send_message(
    ADMIN_ID,
    f"✉️ رسالة جديدة من صاحب القضية\n\n"
    f"رقم القضية: #{case_id}\n"
    f"معرف المستخدم: {message.from_user.id}\n\n"
    f"الرسالة:\n{user_text}",
    reply_markup=InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text="↩️ الرد على المستخدم",
                    callback_data=f"admin_reply:{case_id}:{message.from_user.id}"
                )
            ]
        ]
    )
)
    except Exception:
        logging.exception("USER_MESSAGE_NOTIFICATION_FAILED")

    await message.answer(
        "✅ تم تسجيل رسالتك وإبلاغ الإدارة."
    )
async def main():
    await init_db()

    log.info("DATABASE_INITIALIZED")

    me = await bot.get_me()

    log.info(
        "BOT_STARTED: @%s | ID: %s",
        me.username,
        me.id
    )

    await dp.start_polling(bot)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        log.info("BOT_STOPPED")
