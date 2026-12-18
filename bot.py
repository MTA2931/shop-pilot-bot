
import asyncio
import logging
import os
from urllib.parse import quote

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

from api_client import api
from config import TELEGRAM_BOT_TOKEN


logger = logging.getLogger(__name__)

PAYMENT_CARD_NUMBER = os.getenv("PAYMENT_CARD_NUMBER", "").strip()
PAYMENT_CARD_HOLDER = os.getenv("PAYMENT_CARD_HOLDER", "").strip()

PAYMENT_DEADLINE_MINUTES = 30
MAX_PRODUCTS = 20
MAX_ORDERS = 15


if not TELEGRAM_BOT_TOKEN:
    raise RuntimeError("TELEGRAM_BOT_TOKEN is missing!")

if not PAYMENT_CARD_NUMBER or not PAYMENT_CARD_HOLDER:
    raise RuntimeError(
        "PAYMENT_CARD_NUMBER and PAYMENT_CARD_HOLDER "
        "must be configured in .env"
    )


# ==================================================
# Helpers
# ==================================================

async def api_call(method, *args, **kwargs):
    """Run synchronous API requests without blocking Telegram's event loop."""
    return await asyncio.to_thread(method, *args, **kwargs)


def unwrap(data, key):
    """Support API responses that may wrap an object in a named key."""
    if isinstance(data, dict) and isinstance(data.get(key), dict):
        return data[key]
    return data


def format_amount(value):
    try:
        return f"{int(float(value)):,}"
    except (TypeError, ValueError):
        return str(value or 0)


def get_order_number(order):
    return str(order.get("order_number") or order.get("id") or "-")


def payment_status_label(status):
    labels = {
        "not_required": "بدون نیاز به پرداخت",
        "awaiting_receipt": "منتظر ارسال رسید",
        "submitted": "رسید در انتظار بررسی",
        "approved": "پرداخت تأیید شده",
        "rejected": "رسید رد شده",
        "expired": "مهلت پرداخت تمام شده",
    }
    return labels.get(status, status or "نامشخص")


def main_menu():
    keyboard = [
        [
            InlineKeyboardButton(
                "📦 مشاهده محصولات",
                callback_data="products",
            )
        ],
        [
            InlineKeyboardButton(
                "🛒 سفارش‌های من",
                callback_data="orders",
            )
        ],
    ]
    return InlineKeyboardMarkup(keyboard)


def contact_keyboard():
    keyboard = [
        [
            KeyboardButton(
                "📱 ارسال شماره تلفن",
                request_contact=True,
            )
        ]
    ]
    return ReplyKeyboardMarkup(
        keyboard,
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def order_receipt_keyboard(order_number):
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "📸 ارسال رسید این سفارش",
                callback_data=f"receipt:{order_number}",
            )
        ],
        [
            InlineKeyboardButton(
                "🛒 سفارش‌های من",
                callback_data="orders",
            )
        ],
    ])


async def send_menu(message):
    await message.reply_text(
        "سلام! 👋\n\n"
        "به فروشگاه خوش آمدید.\n"
        "از منوی زیر می‌توانید محصولات را مشاهده "
        "و سفارش خود را ثبت کنید.",
        reply_markup=main_menu(),
    )


async def require_registered(update):
    """The backend remains the source of truth for customer access."""
    telegram_id = update.effective_user.id

    try:
        result = await api_call(api.get_me, telegram_id)
        return result
    except Exception:
        logger.exception("Customer authentication check failed")
        await update.effective_message.reply_text(
            "برای استفاده از ربات ابتدا باید شماره تلفن خود را ثبت کنید.",
            reply_markup=contact_keyboard(),
        )
        return None


# ==================================================
# Start / Registration
# ==================================================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()

    await update.message.reply_text(
        "سلام! 👋\n\n"
        "برای استفاده از ربات فروشگاه، لطفاً شماره تلفن خود را "
        "با دکمه زیر ارسال کنید.\n\n"
        "شماره تلفن فقط برای شناسایی حساب مشتری و ثبت سفارش "
        "استفاده می‌شود.",
        reply_markup=contact_keyboard(),
    )


async def contact_handler(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    contact = update.message.contact
    user = update.effective_user

    if not contact:
        return

    # Only accept the contact belonging to the sender.
    if contact.user_id != user.id:
        await update.message.reply_text(
            "⛔ لطفاً شماره تلفن متعلق به حساب تلگرام خودتان "
            "را ارسال کنید."
        )
        return

    try:
        result = await api_call(
            api.register_customer,
            telegram_id=user.id,
            phone=contact.phone_number,
            full_name=user.full_name.strip(),
        )

        status = result.get("status", "active")

        if status == "pending":
            context.user_data["registered"] = False

            await update.message.reply_text(
                "⏳ درخواست اتصال حساب شما ثبت شد.\n\n"
                "درخواست شما برای بررسی به مدیر فروشگاه ارسال شده است. "
                "پس از تأیید، امکان استفاده از ربات را خواهید داشت.",
                reply_markup=ReplyKeyboardRemove(),
            )
            return

        if status == "rejected":
            context.user_data["registered"] = False

            await update.message.reply_text(
                "❌ درخواست اتصال حساب شما تأیید نشد.\n"
                "لطفاً با پشتیبانی فروشگاه تماس بگیرید.",
                reply_markup=ReplyKeyboardRemove(),
            )
            return

        context.user_data["registered"] = True

        customer = result.get("customer") or {}

        await update.message.reply_text(
            "✅ حساب شما با موفقیت شناسایی شد!\n\n"
            f"👤 نام: {customer.get('full_name', user.full_name)}\n\n"
            "اکنون می‌توانید از امکانات فروشگاه استفاده کنید.",
            reply_markup=ReplyKeyboardRemove(),
        )

        await send_menu(update.message)

    except Exception as exc:
        logger.exception("Registration error")

        await update.message.reply_text(
            f"❌ ثبت‌نام انجام نشد:\n{exc}",
            reply_markup=ReplyKeyboardRemove(),
        )


# ==================================================
# Products
# ==================================================

async def show_products(
    update: Update,
    telegram_id: int,
    message=None,
):
    target = message or update.effective_message

    data = await api_call(api.get_products, telegram_id)
    products = data.get("products", [])

    if not products:
        await target.reply_text(
            "📦 در حال حاضر محصولی برای نمایش وجود ندارد."
        )
        return

    buttons = []

    for product in products[:MAX_PRODUCTS]:
        if product.get("is_out_of_stock"):
            continue

        stock = product.get("stock_quantity", 0)

        if stock <= 0:
            continue

        buttons.append([
            InlineKeyboardButton(
                f"{product['name']} | "
                f"{format_amount(product.get('price'))} تومان",
                callback_data=f"product:{product['id']}",
            )
        ])

    if not buttons:
        await target.reply_text(
            "در حال حاضر تمام محصولات ناموجود هستند."
        )
        return

    buttons.append([
        InlineKeyboardButton(
            "🔙 منوی اصلی",
            callback_data="menu",
        )
    ])

    await target.reply_text(
        "📦 محصولات موجود فروشگاه:\n\n"
        "برای مشاهده جزئیات و ثبت سفارش، محصول موردنظر را انتخاب کنید:",
        reply_markup=InlineKeyboardMarkup(buttons),
    )


async def show_product(
    query,
    context: ContextTypes.DEFAULT_TYPE,
    telegram_id: int,
    product_id: int,
):
    data = await api_call(
        api.get_product,
        telegram_id,
        product_id,
    )

    product = unwrap(data, "product")

    stock = int(product.get("stock_quantity", 0))

    if stock <= 0:
        await query.message.reply_text(
            "❌ این محصول در حال حاضر موجود نیست."
        )
        return

    context.user_data["flow"] = {
        "type": "order",
        "step": "quantity",
        "product_id": product_id,
        "product_name": product["name"],
        "price": product["price"],
        "stock": stock,
    }

    await query.message.reply_text(
        f"📦 {product['name']}\n\n"
        f"💰 قیمت واحد: {format_amount(product['price'])} تومان\n"
        f"📊 موجودی: {stock}\n\n"
        "لطفاً تعداد موردنظر را ارسال کنید.\n"
        "برای لغو عملیات دستور /cancel را بفرستید."
    )


# ==================================================
# Orders
# ==================================================

async def show_orders(
    update: Update,
    telegram_id: int,
    message=None,
):
    target = message or update.effective_message

    data = await api_call(api.get_my_orders, telegram_id)
    orders = data.get("orders", [])

    if not orders:
        await target.reply_text(
            "🛒 هنوز سفارشی ثبت نکرده‌اید.",
            reply_markup=main_menu(),
        )
        return

    for order in orders[:MAX_ORDERS]:
        order_number = get_order_number(order)

        lines = [
            f"🧾 شماره سفارش: {order_number}",
            f"💰 مبلغ: {format_amount(order.get('total_amount'))} تومان",
            f"📌 وضعیت سفارش: {order.get('status_label', order.get('status', '-'))}",
            f"💳 وضعیت پرداخت: {payment_status_label(order.get('payment_status'))}",
        ]

        status = order.get("payment_status")
        keyboard = None

        if status in ("awaiting_receipt", "rejected"):
            keyboard = order_receipt_keyboard(order_number)

        elif status == "submitted":
            lines.append("⏳ رسید شما دریافت شده و منتظر بررسی مدیر است.")

        elif status == "approved":
            lines.append("✅ پرداخت شما تأیید شده است.")

        elif status == "expired":
            lines.append("⌛ مهلت ارسال رسید این سفارش به پایان رسیده است.")

        await target.reply_text(
            "\n".join(lines),
            reply_markup=keyboard,
        )


# ==================================================
# Payment / Receipt
# ==================================================

def payment_instructions(order):
    order_number = get_order_number(order)

    return (
        "🎉 سفارش شما با موفقیت ثبت شد!\n\n"
        f"🧾 شماره پیگیری: {order_number}\n"
        f"💰 مبلغ قابل پرداخت: "
        f"{format_amount(order.get('total_amount'))} تومان\n\n"
        "💳 اطلاعات کارت‌به‌کارت:\n"
        f"شماره کارت: {PAYMENT_CARD_NUMBER}\n"
        f"به نام: {PAYMENT_CARD_HOLDER}\n\n"
        f"⏳ لطفاً حداکثر تا {PAYMENT_DEADLINE_MINUTES} دقیقه "
        "تصویر رسید پرداخت را در همین گفت‌وگو ارسال کنید.\n\n"
        "⚠️ در صورت ارسال نکردن رسید در مهلت تعیین‌شده، "
        "سفارش به‌صورت خودکار لغو خواهد شد."
    )


async def select_receipt_order(
    query,
    context: ContextTypes.DEFAULT_TYPE,
    order_number: str,
):
    context.user_data["awaiting_receipt_order"] = order_number

    await query.message.reply_text(
        f"📸 لطفاً تصویر رسید پرداخت سفارش {order_number} را ارسال کنید.\n\n"
        "فقط تصویر رسید را به‌صورت عکس ارسال کنید."
    )


async def upload_receipt(
    telegram_id: int,
    order_number: str,
    image_bytes: bytes,
):
    """
    Uses the existing ShopPilotAPI.request method.
    Content-Type=None removes the session JSON header so requests
    can set the correct multipart boundary automatically.
    """
    endpoint = (
        f"telegram/orders/{quote(str(order_number), safe='')}/receipt"
    )

    return await api_call(
        api.request,
        "POST",
        endpoint,
        telegram_id,
        headers={"Content-Type": None},
        files={
            "receipt": (
                f"receipt_{order_number}.jpg",
                image_bytes,
                "image/jpeg",
            )
        },
    )


async def receipt_handler(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    telegram_id = update.effective_user.id
    order_number = context.user_data.get("awaiting_receipt_order")

    # Recover the pending order after a bot restart.
    if not order_number:
        try:
            data = await api_call(api.get_my_orders, telegram_id)
            orders = data.get("orders", [])

            pending = [
                order for order in orders
                if order.get("payment_status") in (
                    "awaiting_receipt",
                    "rejected",
                )
            ]

            if len(pending) == 1:
                order_number = get_order_number(pending[0])
                context.user_data["awaiting_receipt_order"] = order_number

            elif len(pending) > 1:
                buttons = [
                    [
                        InlineKeyboardButton(
                            f"سفارش {get_order_number(order)}",
                            callback_data=f"receipt:{get_order_number(order)}",
                        )
                    ]
                    for order in pending[:10]
                ]

                await update.message.reply_text(
                    "برای ارسال رسید، ابتدا سفارش موردنظر را انتخاب کنید. "
                    "سپس تصویر رسید را دوباره ارسال کنید.",
                    reply_markup=InlineKeyboardMarkup(buttons),
                )
                return

            else:
                await update.message.reply_text(
                    "❌ سفارش بازی که منتظر رسید باشد پیدا نشد."
                )
                return

        except Exception:
            logger.exception("Could not find pending receipt order")
            await update.message.reply_text(
                "❌ دریافت اطلاعات سفارش ناموفق بود. لطفاً دوباره تلاش کنید."
            )
            return

    try:
        photo = update.message.photo[-1]
        telegram_file = await photo.get_file()
        image_bytes = bytes(
            await telegram_file.download_as_bytearray()
        )

        await upload_receipt(
            telegram_id,
            order_number,
            image_bytes,
        )

        context.user_data.pop("awaiting_receipt_order", None)

        await update.message.reply_text(
            "✅ تصویر رسید شما با موفقیت دریافت شد.\n\n"
            f"🧾 شماره سفارش: {order_number}\n"
            "⏳ رسید برای بررسی به مدیر فروشگاه ارسال شد.\n"
            "پس از بررسی، وضعیت پرداخت شما به‌روزرسانی می‌شود.",
            reply_markup=main_menu(),
        )

    except Exception as exc:
        logger.exception("Receipt upload error")

        await update.message.reply_text(
            f"❌ ارسال رسید انجام نشد:\n{exc}\n\n"
            "لطفاً دوباره تصویر را ارسال کنید."
        )


# ==================================================
# Automatic order expiration
# ==================================================

async def expire_orders_job(context: ContextTypes.DEFAULT_TYPE):
    """
    Calls the backend expiration endpoint.
    The backend must cancel expired orders and return their Telegram IDs.
    """
    try:
        result = await api_call(
            api.request,
            "POST",
            "telegram/expire-orders",
            0,
        )

        expired_orders = result.get("expired_orders", [])

        for order in expired_orders:
            telegram_id = order.get("telegram_id")
            order_number = order.get("order_number", "-")

            if not telegram_id:
                continue

            try:
                await context.bot.send_message(
                    chat_id=int(telegram_id),
                    text=(
                        "⌛ مهلت ارسال رسید پرداخت به پایان رسید.\n\n"
                        f"🧾 شماره سفارش: {order_number}\n"
                        "❌ سفارش شما به‌صورت خودکار لغو شد.\n\n"
                        "برای ثبت سفارش جدید می‌توانید از منوی اصلی استفاده کنید."
                    ),
                    reply_markup=main_menu(),
                )

            except Exception:
                logger.exception(
                    "Could not notify customer for expired order %s",
                    order_number,
                )

    except Exception:
        logger.exception("Order expiration job failed")


# ==================================================
# Callback handler
# ==================================================

async def button_handler(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    query = update.callback_query
    await query.answer()

    telegram_id = update.effective_user.id
    action = query.data or ""

    try:
        if action == "menu":
            context.user_data.pop("flow", None)

            await query.message.reply_text(
                "منوی اصلی:",
                reply_markup=main_menu(),
            )

        elif action == "products":
            await show_products(
                update,
                telegram_id,
                query.message,
            )

        elif action == "orders":
            await show_orders(
                update,
                telegram_id,
                query.message,
            )

        elif action.startswith("product:"):
            product_id = int(action.split(":", 1)[1])

            await show_product(
                query,
                context,
                telegram_id,
                product_id,
            )

        elif action.startswith("receipt:"):
            order_number = action.split(":", 1)[1]

            await select_receipt_order(
                query,
                context,
                order_number,
            )

    except Exception:
        logger.exception("Button handler error")

        await query.message.reply_text(
            "❌ خطا در انجام عملیات. لطفاً دوباره تلاش کنید."
        )


async def payment_notifications_job(
    context: ContextTypes.DEFAULT_TYPE
):
    """
    Fetch reviewed payment receipts and notify customers.
    """

    try:
        data = await api_call(
            api.get_payment_notifications
        )

        notifications = data.get("notifications", [])

        for notification in notifications:

            telegram_id = notification.get("telegram_id")
            order_id = notification.get("order_id")
            order_number = notification.get("order_number")
            payment_status = notification.get("payment_status")

            if not telegram_id or not order_id:
                continue

            if payment_status == "approved":

                message = (
                    "✅ پرداخت شما تأیید شد!\n\n"
                    f"🧾 شماره سفارش: {order_number}\n"
                    "💳 رسید پرداخت شما توسط مدیر فروشگاه "
                    "با موفقیت تأیید شد.\n\n"
                    "📦 سفارش شما وارد مرحله پردازش شده است."
                )

                keyboard = main_menu()

            elif payment_status == "rejected":

                message = (
                    "❌ رسید پرداخت شما تأیید نشد.\n\n"
                    f"🧾 شماره سفارش: {order_number}\n\n"
                    "لطفاً تصویر رسید را بررسی کنید و در صورت "
                    "باقی بودن مهلت پرداخت، تصویر صحیح را مجدداً ارسال کنید."
                )

                keyboard = order_receipt_keyboard(order_number)

            else:
                continue

            try:
                # Send notification to customer.
                await context.bot.send_message(
                    chat_id=int(telegram_id),
                    text=message,
                    reply_markup=keyboard,
                )

                # Acknowledge only after successful delivery.
                await api_call(
                    api.acknowledge_payment_notification,
                    order_id
                )

                logger.info(
                    "Payment notification sent. Order: %s",
                    order_number
                )

            except Exception:
                logger.exception(
                    "Could not send payment notification. Order: %s",
                    order_number
                )

    except Exception:
        logger.exception("Payment notification job failed")


# ==================================================
# Text handler
# ==================================================

async def text_handler(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    flow = context.user_data.get("flow")

    if not flow:
        await update.message.reply_text(
            "لطفاً از منوی اصلی یک گزینه انتخاب کنید.",
            reply_markup=main_menu(),
        )
        return

    value = update.message.text.strip()

    if flow["type"] == "order" and flow["step"] == "quantity":
        try:
            quantity = int(value)

        except ValueError:
            await update.message.reply_text(
                "❌ تعداد باید یک عدد صحیح باشد."
            )
            return

        if quantity <= 0:
            await update.message.reply_text(
                "تعداد باید بیشتر از صفر باشد."
            )
            return

        if quantity > flow["stock"]:
            await update.message.reply_text(
                f"❌ موجودی کافی نیست.\n"
                f"حداکثر تعداد قابل سفارش: {flow['stock']}"
            )
            return

        telegram_id = update.effective_user.id

        try:
            result = await api_call(
                api.create_order,
                telegram_id,
                products=[
                    {
                        "product_id": flow["product_id"],
                        "quantity": quantity,
                    }
                ],
            )

            order = unwrap(result, "order")
            order_number = get_order_number(order)

            context.user_data.pop("flow", None)

            # Remember the order for the next receipt photo.
            context.user_data["awaiting_receipt_order"] = order_number

            await update.message.reply_text(
                payment_instructions(order),
                reply_markup=order_receipt_keyboard(order_number),
            )

        except Exception as exc:
            logger.exception("Order creation error")

            context.user_data.pop("flow", None)

            await update.message.reply_text(
                f"❌ ثبت سفارش انجام نشد:\n{exc}",
                reply_markup=main_menu(),
            )


# ==================================================
# Cancel
# ==================================================

async def cancel(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    context.user_data.pop("flow", None)
    context.user_data.pop("awaiting_receipt_order", None)

    await update.message.reply_text(
        "عملیات لغو شد.",
        reply_markup=main_menu(),
    )

# ==================================================
# Customer registration notifications
# ==================================================

async def customer_notifications_job(
    context: ContextTypes.DEFAULT_TYPE
):
    try:
        result = await api_call(
            api.get_customer_notifications
        )

        notifications = result.get("notifications", [])

        for notification in notifications:

            telegram_id = notification.get("telegram_id")
            account_id = notification.get("account_id")
            full_name = notification.get("full_name", "مشتری")
            status = notification.get("status")

            if not telegram_id or not account_id:
                continue

            if status == "active":

                message = (
                    "🎉 تبریک! درخواست عضویت شما تأیید شد.\n\n"
                    f"👤 نام: {full_name}\n\n"
                    "✅ حساب شما در فروشگاه فعال شد.\n"
                    "اکنون می‌توانید از طریق ربات:\n\n"
                    "📦 محصولات را مشاهده کنید.\n"
                    "🛒 سفارش ثبت کنید.\n"
                    "📋 سفارش‌های قبلی خود را ببینید.\n\n"
                    "برای شروع، از منوی اصلی استفاده کنید."
                )

                keyboard = main_menu()

            elif status == "rejected":

                message = (
                    "❌ درخواست عضویت شما تأیید نشد.\n\n"
                    f"👤 نام: {full_name}\n\n"
                    "در حال حاضر امکان استفاده از خدمات "
                    "ربات برای حساب شما وجود ندارد.\n\n"
                    "برای اطلاعات بیشتر یا پیگیری درخواست، "
                    "لطفاً با پشتیبانی فروشگاه تماس بگیرید."
                )

                keyboard = None

            else:
                continue

            try:
                await context.bot.send_message(
                    chat_id=int(telegram_id),
                    text=message,
                    reply_markup=keyboard,
                )

                await api_call(
                    api.acknowledge_customer_notification,
                    account_id
                )

                logger.info(
                    "Customer notification sent: account=%s status=%s",
                    account_id,
                    status
                )

            except Exception:
                logger.exception(
                    "Could not notify Telegram customer: %s",
                    telegram_id
                )

    except Exception:
        logger.exception("Customer notification job failed")

# ==================================================
# Main
# ==================================================

def main():
    application = (
        ApplicationBuilder()
        .token(TELEGRAM_BOT_TOKEN)
        .build()
    )

    application.add_handler(
        CommandHandler("start", start)
    )

    application.add_handler(
        CommandHandler("cancel", cancel)
    )

    application.add_handler(
        CallbackQueryHandler(button_handler)
    )

    application.add_handler(
        MessageHandler(
            filters.CONTACT,
            contact_handler,
        )
    )

    application.add_handler(
        MessageHandler(
            filters.PHOTO,
            receipt_handler,
        )
    )

    application.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            text_handler,
        )
    )

    # JobQueue is provided by python-telegram-bot[job-queue].
    if application.job_queue is None:
        raise RuntimeError(
            "JobQueue is unavailable. Install "
            "python-telegram-bot[job-queue]==21.10"
        )

    application.job_queue.run_repeating(
        expire_orders_job,
        interval=60,
        first=10,
        name="telegram-order-expiration",
    )

    application.job_queue.run_repeating(
        payment_notifications_job,
        interval=10,
        first=5,
        name="telegram-payment-notifications",
    )

    application.job_queue.run_repeating(
        expire_orders_job,
        interval=60,
        first=10,
        name="telegram-order-expiration",
    )

    logger.info("ShopPilot Customer Bot started.")
    application.run_polling()


if __name__ == "__main__":
    main()
