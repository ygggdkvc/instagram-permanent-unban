import asyncio
import logging
import os
import re
from datetime import datetime, timezone

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    Message, CallbackQuery, InlineKeyboardMarkup, InlineKeyboardButton
)
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from playwright.async_api import async_playwright
from database import init_db, add_user, get_user, set_user_status, create_case, get_case, list_open_cases, update_case, get_stats, get_user_open_case

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("instagram-recovery-bot")

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
ADMIN_ID = int(os.getenv("ADMIN_ID", "0"))
SUPPORT_INFO_URL = os.getenv("SUPPORT_INFO_URL", "https://help.instagram.com/")

if not BOT_TOKEN or not ADMIN_ID:
    raise RuntimeError("Set BOT_TOKEN and ADMIN_ID environment variables.")

dp = Dispatcher()

def main_menu():
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="➕ تقديم حساب للمراجعة", callback_data="new_case")],
        [InlineKeyboardButton(text="📂 حالة قضيتي", callback_data="my_case")],
        [InlineKeyboardButton(text="ℹ️ معلومات مهمة", callback_data="info")]
    ])

def admin_case_keyboard(case_id: int):
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ الموافقة على تقديم الطلب", callback_data=f"caseapprove:{case_id}"), InlineKeyboardButton(text="❌ رفض تقديم الطلب", callback_data=f"casereject:{case_id}")],
        [
            InlineKeyboardButton(text="🟡 قيد المراجعة", callback_data=f"status:{case_id}:reviewing"),
            InlineKeyboardButton(text="📨 متابعة عبر القناة الرسمية", callback_data=f"status:{case_id}:official_followup")
        ],
        [
            InlineKeyboardButton(text="📝 نحتاج معلومات من المستخدم", callback_data=f"status:{case_id}:needs_user"),
            InlineKeyboardButton(text="✅ تم استرداد الحساب", callback_data=f"status:{case_id}:restored")
        ],
        [InlineKeyboardButton(text="⛔ تعذر الاسترداد / إغلاق", callback_data=f"status:{case_id}:closed")]
    ])

STATUS_AR = {
    "pending_approval": "بانتظار موافقة المدير على التقديم",
    "rejected": "تم رفض تقديم الطلب من المدير",
    "submitted": "وافق المدير على متابعة الطلب داخل البوت",
    "reviewing": "قيد المراجعة",
    "official_followup": "متابعة عبر القناة الرسمية (بحاجة إلى تأكيد خارجي)",
    "needs_user": "نحتاج معلومات من صاحب الحساب",
    "restored": "تم تأكيد استرداد الحساب",
    "closed": "أُغلقت القضية"
}

def valid_username(value: str) -> str | None:
    value = value.strip()
    if value.startswith("https://www.instagram.com/"):
        value = value.split("instagram.com/", 1)[1].split("/", 1)[0]
    value = value.lstrip("@").strip()
    if re.fullmatch(r"[A-Za-z0-9._]{1,30}", value):
        return value
    return None

async def send_admin_case(bot: Bot, case):
    text = (
        f"🆕 <b>طلب يحتاج موافقتك قبل التقديم #{case['id']}</b>\n"
        f"المستخدم: <code>{case['telegram_id']}</code>\n"
        f"يوزر إنستغرام: <code>@{case['username']}</code>\n"
        f"الحالة: {STATUS_AR.get(case['status'], case['status'])}\n"
        f"وقت الإنشاء: {case['created_at']}\n\n"
        "اختر الموافقة أو الرفض. لن يبدأ أي إجراء متابعة قبل موافقتك.\n"
        "تنبيه: موافقتك هنا لا تعني أن Meta استلمت قضية. يلزم استخدام قناة دعم رسمية متاحة لصاحب الحساب."
    )
    await bot.send_message(ADMIN_ID, text, reply_markup=admin_case_keyboard(case["id"]))

@dp.message(CommandStart())
async def start(message: Message):
    user_id = message.from_user.id
    await add_user(user_id, message.from_user.username or "")
    user = await get_user(user_id)
    if user["status"] == "approved" or user_id == ADMIN_ID:
        await message.answer(
            "مرحباً بك في <b>Instagram Permanent Recovery Desk</b>.\n\n"
            "أرسل اسم مستخدم إنستغرام للحساب المعطّل نهائياً، أو اختر من القائمة.",
            reply_markup=main_menu()
        )
    elif user["status"] == "blocked":
        await message.answer("تم إيقاف صلاحية استخدامك لهذا البوت. تواصل مع الإدارة إذا كنت تعتقد أن ذلك بالخطأ.")
    else:
        await message.answer("🔐 استخدام البوت يتطلب موافقة المدير. تم إرسال طلب الانضمام.")
        try:
            kb = InlineKeyboardMarkup(inline_keyboard=[[
                InlineKeyboardButton(text="✅ موافقة", callback_data=f"approve:{user_id}"),
                InlineKeyboardButton(text="❌ رفض", callback_data=f"reject:{user_id}")
            ]])
            await message.bot.send_message(
                ADMIN_ID,
                f"طلب انضمام جديد\nالمعرف: <code>{user_id}</code>\nاسم تيليجرام: @{message.from_user.username or 'غير متوفر'}",
                reply_markup=kb
            )
        except Exception:
            log.exception("Could not notify admin")

@dp.callback_query(F.data.startswith("approve:"))
async def approve_user(callback: CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("غير مصرح.", show_alert=True)
        return
    target = int(callback.data.split(":")[1])
    await set_user_status(target, "approved")
    await callback.message.edit_text(f"✅ تمت الموافقة على المستخدم <code>{target}</code>.")
    await callback.bot.send_message(target, "تمت الموافقة على عضويتك. أرسل يوزر الحساب المعطّل للبدء.", reply_markup=main_menu())
    await callback.answer("تمت الموافقة")

@dp.callback_query(F.data.startswith("reject:"))
async def reject_user(callback: CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("غير مصرح.", show_alert=True)
        return
    target = int(callback.data.split(":")[1])
    await set_user_status(target, "blocked")
    await callback.message.edit_text(f"❌ تم رفض/إيقاف المستخدم <code>{target}</code>.")
    await callback.bot.send_message(target, "لم تتم الموافقة على طلب الانضمام.")
    await callback.answer("تم الرفض")

@dp.callback_query(F.data == "new_case")
async def new_case_prompt(callback: CallbackQuery):
    user = await get_user(callback.from_user.id)
    if callback.from_user.id != ADMIN_ID and (not user or user["status"] != "approved"):
        await callback.answer("تحتاج إلى موافقة المدير أولاً.", show_alert=True)
        return
    await callback.message.answer("أرسل يوزر الحساب فقط، مثال: <code>@example</code>")
    await callback.answer()

@dp.callback_query(F.data == "my_case")
async def my_case(callback: CallbackQuery):
    case = await get_user_open_case(callback.from_user.id)
    if not case:
        await callback.message.answer("لا توجد لديك قضية مفتوحة حالياً.")
    else:
        await callback.message.answer(
            f"📂 قضيتك رقم <b>#{case['id']}</b>\n"
            f"الحساب: <code>@{case['username']}</code>\n"
            f"الحالة: <b>{STATUS_AR.get(case['status'], case['status'])}</b>\n"
            f"آخر تحديث: {case['updated_at']}"
        )
    await callback.answer()

@dp.callback_query(F.data == "info")
async def info(callback: CallbackQuery):
    await callback.message.answer(
        "ℹ️ <b>معلومات مهمة</b>\n"
        "هذا البوت ينظم طلبات مراجعة الحسابات المعطّلة ويتابعها مع الإدارة.\n"
        "لا توجد واجهة عامة من إنستغرام تسمح بفك التعطيل أو فتح محادثة بشرية تلقائياً بمجرد اليوزر. "
        "الوصول إلى موظف دعم يعتمد على أهلية الحساب والقنوات التي تتيحها Meta.\n"
        "قد يطلب إنستغرام من صاحب الحساب إثبات الملكية أو إكمال تحقق بشري. "
        "لا ترسل كلمة مرورك أو رموز تسجيل الدخول لأي شخص.\n\n"
        f"مركز المساعدة الرسمي: {SUPPORT_INFO_URL}"
    )
    await callback.answer()

@dp.message(F.text & ~F.text.startswith("/"))
async def receive_username(message: Message):
    user_id = message.from_user.id
    user = await get_user(user_id)
    if user_id != ADMIN_ID and (not user or user["status"] != "approved"):
        await message.answer("استخدام البوت يتطلب موافقة المدير. أرسل /start لطلب الانضمام.")
        return

    username = valid_username(message.text)
    if not username:
        await message.answer("لم أتعرف على اسم المستخدم. أرسل اليوزر فقط، مثل <code>@example</code>.")
        return

    existing = await get_user_open_case(user_id)
    if existing:
        await message.answer(
            f"لديك قضية مفتوحة بالفعل رقم <b>#{existing['id']}</b> للحساب <code>@{existing['username']}</code>.\n"
            "يمكنك متابعة حالتها من زر «حالة قضيتي»."
        )
        return

    case_id = await create_case(user_id, username)
    case = await get_case(case_id)
    await message.answer(
        f"⏳ تم إرسال طلبك رقم <b>#{case_id}</b> للحساب <code>@{username}</code> إلى المدير.\n\n"
        "لن يتم اعتماد الطلب أو بدء متابعته إلا بعد موافقة المدير. ستصلك رسالة عند الموافقة أو الرفض.\n"
        "تنبيه: إرسال اليوزر وحده لا يتيح التحقق من ملكية الحساب أو فتح قضية لدى Meta تلقائياً، ولا يمكن ضمان الاسترداد."
    )
    await send_admin_case(message.bot, case)

@dp.callback_query(F.data.startswith("caseapprove:"))
async def approve_case_submission(callback: CallbackQuery):
    if callback.from_user.id != ADMIN_ID:
        await callback.answer("غير مصرح.", show_alert=True)
        return

    case_id = int(callback.data.split(":")[1])
    case = await get_case(case_id)

    if not case or case["status"] != "pending_approval":
        await callback.answer("هذا الطلب تمت معالجته مسبقاً أو غير موجود.", show_alert=True)
        return

    await update_case(case_id, "submitted")

    await callback.message.edit_text(
        f"✅ وافق المدير على متابعة الطلب #{case_id}\n"
        f"المستخدم: <code>{case['telegram_id']}</code>\n"
        f"الحساب: <code>@{case['username']}</code>\n"
        "موافقة إدارية داخل البوت فقط؛ ليست تأكيداً من Meta."
    )

    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(
            text="🔎 فحص قنوات الدعم الرسمية",
            callback_data=f"supportcheck:{case_id}"
        )]
    ])

    await callback.bot.send_message(
        case["telegram_id"],
        f"✅ وافق المدير على متابعة طلبك رقم <b>#{case_id}</b> "
        f"للحساب <code>@{case['username']}</code>.\n"
        "يمكنك الضغط على الزر لفحص صفحة المساعدة الرسمية.\n"
        "هذا الفحص لا يفتح قضية لدى Meta.",
        reply_markup=keyboard
    )

    await callback.answer("تمت الموافقة على الطلب")
    case_id = int(callback.data.split(":")[1])
case = await get_case(case_id)

if not case or case["status"] != "pending_approval":
    await callback.answer("هذا الطلب تمت معالجته مسبقاً أو غير موجود.", show_alert=True)
    return

await update_case(case_id, "rejected")

await callback.message.edit_text(
    f"❌ تم رفض تقديم الطلب #{case_id}\n"
    f"المستخدم: <code>{case['telegram_id']}</code>\n"
    f"الحساب: <code>@{case['username']}</code>"
)

await callback.bot.send_message(
    case["telegram_id"],
    f"❌ لم يوافق المدير على تقديم طلبك رقم <b>#{case_id}</b> "
    f"للحساب <code>@{case['username']}</code>."
)

await callback.answer("تم رفض الطلب")case_id = int(callback.data.split(":")[1])
case = await get_case(case_id)

if not case or case["status"] != "pending_approval":
    await callback.answer("الطلب غير موجود أو تمت معالجته.", show_alert=True)
    return

await update_case(case_id, "rejected")

await callback.message.edit_text(
    f"❌ تم رفض الطلب #{case_id}\n"
    f"المستخدم: <code>{case['telegram_id']}</code>\n"
    f"الحساب: <code>@{case['username']}</code>"
)

await callback.bot.send_message(
    case["telegram_id"],
    f"❌ لم تتم الموافقة على طلبك #{case_id}."
)

await callback.answer("تم رفض الطلب")
async def user_support_check(callback: CallbackQuery):
    case_id = int(callback.data.split(":")[1])
    case = await get_case(case_id)

    if not case or case["telegram_id"] != callback.from_user.id:
        await callback.answer("غير مصرح.", show_alert=True)
        return

    if case["status"] not in ("submitted", "reviewing", "official_followup"):
        await callback.answer("يجب موافقة المدير أولاً.", show_alert=True)
        return

    await callback.answer()
    await callback.message.answer("⏳ جارٍ فحص صفحة المساعدة الرسمية...")

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)

            try:
                page = await browser.new_page()
                response = await page.goto(
                    "https://help.instagram.com/",
                    wait_until="domcontentloaded",
                    timeout=60000
                )

                status = response.status if response else "غير معروف"

                await callback.message.answer(
                    "✅ انتهى فحص صفحة المساعدة الرسمية.\n"
                    f"HTTP Status: {status}\n"
                    f"العنوان: {page.url}\n"
                    "هذا فحص للصفحة العامة فقط، ولا يفتح قضية أو يتواصل مع موظف Meta."
                )

            finally:
                await browser.close()

    except Exception as e:
        log.exception("USER_SUPPORT_CHECK_FAILED")
        await callback.message.answer(
            f"❌ تعذر الفحص: {str(e)[:400]}"
        )
@dp.message(Command("stats"))
async def admin_stats(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    stats = await get_stats()
    await message.answer(
        "📊 <b>إحصائيات البوت</b>\n"
        f"المستخدمون: {stats['users']}\n"
        f"القضايا الكلية: {stats['cases']}\n"
        f"القضايا المفتوحة: {stats['open_cases']}\n"
        f"المستردة (بعد تأكيد المدير): {stats['restored']}"
    )
    
@dp.message(Command("support_test"))
async def support_test(message: Message):
    if message.from_user.id != ADMIN_ID:
        return

    await message.answer("⏳ جارٍ اختبار الوصول إلى دعم Instagram...")

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)

            try:
                page = await browser.new_page()

                response = await page.goto(
                    "https://help.instagram.com/",
                    wait_until="domcontentloaded",
                    timeout=60000
                )

                status = response.status if response else "غير معروف"

                await message.answer(
                    "✅ انتهى اختبار صفحة المساعدة.\n"
                    f"HTTP Status: {status}\n"
                    f"العنوان: {page.url}\n"
                    "ملاحظة: هذا اختبار وصول للصفحة العامة، "
                    "وليس فتح قضية لدى Meta."
                )

            finally:
                await browser.close()

    except Exception as e:
        log.exception("SUPPORT_TEST_FAILED")
        await message.answer(f"❌ فشل الاختبار: {str(e)[:500]}")

@dp.message(Command("reply"))
async def admin_reply(message: Message):
    if message.from_user.id != ADMIN_ID:
        return
    parts = (message.text or "").split(maxsplit=2)
    if len(parts) < 3 or not parts[1].isdigit():
        await message.answer("الاستخدام: <code>/reply رقم_القضية نص_الرسالة</code>")
        return
    case = await get_case(int(parts[1]))
    if not case:
        await message.answer("لم يتم العثور على القضية.")
        return
    await message.bot.send_message(case["telegram_id"], f"📩 رسالة بخصوص قضيتك #{case['id']}:\n\n{parts[2]}")
    await message.answer("تم إرسال الرسالة للمستخدم.")

@dp.message(Command("help"))
async def help_cmd(message: Message):
    if message.from_user.id == ADMIN_ID:
        await message.answer(
            "<b>أوامر المدير</b>\n"
            "/cases — عرض القضايا المفتوحة\n"
            "/stats — الإحصائيات\n"
            "/reply رقم_القضية نص — مراسلة صاحب القضية\n"
            "/help — المساعدة"
        )
    else:
        await message.answer("استخدم الأزرار لإرسال يوزر الحساب ومتابعة القضية.")

async def main():
    await init_db()

    bot = Bot(
        BOT_TOKEN,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML)
    )

    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)

            try:
                page = await browser.new_page()

                await page.goto(
                    "https://www.instagram.com/",
                    wait_until="domcontentloaded",
                    timeout=60000
                )

                log.info("CHROMIUM_BROWSER_TEST_SUCCESS")
                log.info("Instagram title: %s", await page.title())

                await page.goto(
                    "https://help.instagram.com/",
                    wait_until="domcontentloaded",
                    timeout=60000
                )

                log.info(
                    "INSTAGRAM_HELP_PAGE_TITLE: %s",
                    await page.title()
                )
                log.info("INSTAGRAM_HELP_PAGE_URL: %s", page.url)

            finally:
                await browser.close()

    except Exception:
        log.exception("CHROMIUM_BROWSER_TEST_FAILED")

    log.info("Bot started")
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
