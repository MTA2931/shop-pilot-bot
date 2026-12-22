
import asyncio
import logging
import os

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    ReplyKeyboardMarkup,
    ReplyKeyboardRemove,
)
from telegram.error import BadRequest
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


# ==================================================
# CONFIGURATION
# ==================================================

logger = logging.getLogger(__name__)

PAYMENT_CARD_NUMBER = os.getenv("PAYMENT_CARD_NUMBER", "").strip()
PAYMENT_CARD_HOLDER = os.getenv("PAYMENT_CARD_HOLDER", "").strip()

PAYMENT_DEADLINE_MINUTES = 30
LIST_PAGE_SIZE = 6
MAX_RECEIPT_SIZE = 10 * 1024 * 1024

if not TELEGRAM_BOT_TOKEN:
    raise RuntimeError("TELEGRAM_BOT_TOKEN is missing!")

if not PAYMENT_CARD_NUMBER or not PAYMENT_CARD_HOLDER:
    raise RuntimeError(
        "PAYMENT_CARD_NUMBER and PAYMENT_CARD_HOLDER "
        "must be configured."
    )


# ==================================================
# API HELPERS
# ==================================================

async def api_call(method, *args, **kwargs):
    return await asyncio.to_thread(method, *args, **kwargs)


def unwrap(data, key):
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


def order_status_label(order):
    return (
        order.get("status_label")
        or order.get("status")
        or "نامشخص"
    )


def get_pagination(data, requested_page):
    pagination = data.get("pagination") or {}

    page = max(
        int(pagination.get("page", requested_page)),
        1,
    )
    pages = max(
        int(pagination.get("pages", 1)),
        1,
    )
    total = int(pagination.get("total", 0))

    return page, pages, total


# ==================================================
# KEYBOARDS
# ==================================================

def main_menu():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "📦 مشاهده محصولات",
                callback_data="products",
            )
        ],
        [
            InlineKeyboardButton(
                "🛒 سبد خرید",
                callback_data="cart",
            ),
            InlineKeyboardButton(
                "🧾 سفارش‌های من",
                callback_data="orders",
            )
        ],
        [
            InlineKeyboardButton(
                "🚚 پیگیری ارسال سفارش",
                callback_data="shipments",
            )
        ],
        [
            InlineKeyboardButton(
                "👤 اکانت من",
                callback_data="account",
            )
        ],
    ])

def contact_keyboard():
    return ReplyKeyboardMarkup(
        [[
            KeyboardButton(
                "📱 ارسال شماره تلفن",
                request_contact=True,
            )
        ]],
        resize_keyboard=True,
        one_time_keyboard=True,
    )


def pagination_keyboard(page, pages, prefix):
    buttons = [
        InlineKeyboardButton(
            "« قبلی",
            callback_data=(
                f"{prefix}:{page - 1}"
                if page > 1 else "noop"
            ),
        ),
        InlineKeyboardButton(
            f"{page} / {pages}",
            callback_data="noop",
        ),
        InlineKeyboardButton(
            "بعدی »",
            callback_data=(
                f"{prefix}:{page + 1}"
                if page < pages else "noop"
            ),
        ),
    ]

    return [
        buttons,
        [
            InlineKeyboardButton(
                "🏠 منوی اصلی",
                callback_data="menu",
            )
        ],
    ]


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


async def safe_edit(query, text, keyboard):
    try:
        await query.edit_message_text(
            text=text,
            reply_markup=keyboard,
        )
    except BadRequest as exc:
        if "Message is not modified" in str(exc):
            return

        raise


# ==================================================
# START / REGISTRATION
# ==================================================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()

    await update.message.reply_text(
        "سلام! 👋\n\n"
        "به فروشگاه خوش آمدید.\n\n"
        "برای استفاده از امکانات فروشگاه، "
        "لطفاً شماره تلفن خود را ارسال کنید.",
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
        customer = result.get("customer") or {}

        if status == "pending":
            context.user_data["registered"] = False

            await update.message.reply_text(
                "⏳ درخواست اتصال حساب شما ثبت شد.\n\n"
                "درخواست شما برای بررسی به مدیر فروشگاه ارسال شده است.",
                reply_markup=ReplyKeyboardRemove(),
            )
            return

        if status == "rejected":
            context.user_data["registered"] = False

            await update.message.reply_text(
                "❌ درخواست عضویت شما تأیید نشد.\n"
                "لطفاً با پشتیبانی فروشگاه تماس بگیرید.",
                reply_markup=ReplyKeyboardRemove(),
            )
            return

        context.user_data["registered"] = True

        await update.message.reply_text(
            "✅ حساب شما با موفقیت شناسایی شد!\n\n"
            f"👤 نام: {customer.get('full_name', user.full_name)}",
            reply_markup=ReplyKeyboardRemove(),
        )

        await send_menu(update.message)

    except Exception as exc:
        logger.exception("Registration error")

        await update.message.reply_text(
            f"❌ ثبت‌نام انجام نشد:\n{exc}"
        )


async def send_menu(message):
    await message.reply_text(
        "🏠 منوی اصلی\n\n"
        "از این قسمت می‌توانید محصولات و سفارش‌های خود را مدیریت کنید.",
        reply_markup=main_menu(),
    )


# ==================================================
# PRODUCTS
# ==================================================

def format_product_item(product, index):
    return (
        f"{index}. {product.get('name', 'محصول')}\n"
        f"💰 قیمت: {format_amount(product.get('price'))} تومان\n"
        f"📦 موجودی: {product.get('stock_quantity', 0)}"
    )


async def show_products(
    update,
    telegram_id,
    page=1,
    query=None,
):
    data = await api_call(
        api.get_products,
        telegram_id,
        page,
        LIST_PAGE_SIZE,
    )

    products = data.get("products") or []
    current_page, total_pages, total = get_pagination(
        data,
        page,
    )

    if not products:
        text = "📦 محصولی برای نمایش وجود ندارد."

        if query:
            await safe_edit(query, text, main_menu())
        else:
            await update.effective_message.reply_text(
                text,
                reply_markup=main_menu(),
            )
        return

    lines = [
        "📦 محصولات فروشگاه",
        "",
        f"تعداد کل محصولات: {total}",
        "",
    ]

    product_buttons = []

    for index, product in enumerate(products, start=1):
        product_id = product.get("id")

        lines.extend([
            format_product_item(product, index),
            "",
        ])

        product_buttons.append([
            InlineKeyboardButton(
                f"🔹 {product.get('name', 'محصول')}",
                callback_data=f"product:{product_id}",
            )
        ])

    keyboard = (
        product_buttons
        + pagination_keyboard(
            current_page,
            total_pages,
            "products",
        )
    )

    markup = InlineKeyboardMarkup(keyboard)
    text = "\n".join(lines)

    if query:
        await safe_edit(query, text, markup)
    else:
        await update.effective_message.reply_text(
            text,
            reply_markup=markup,
        )


async def show_product(
    query,
    context,
    telegram_id,
    product_id,
):
    data = await api_call(
        api.get_product,
        telegram_id,
        product_id,
    )

    product = unwrap(data, "product")

    if not product:
        await query.message.reply_text(
            "❌ محصول موردنظر پیدا نشد."
        )
        return

    stock = int(product.get("stock_quantity") or 0)

    description = product.get("description") or "توضیحاتی ثبت نشده است."

    text = (
        f"📦 {product.get('name', 'محصول')}\n\n"
        f"📝 توضیحات: {description}\n\n"
        f"💰 قیمت: {format_amount(product.get('price'))} تومان\n"
        f"📊 موجودی: {stock}"
    )

    buttons = []

    if stock > 0:
        buttons.append([
            InlineKeyboardButton(
                "🛒 ثبت سفارش مستقیم",
                callback_data=f"buy:{product_id}",
            )
        ])

    buttons.append([
        InlineKeyboardButton(
            "➕ افزودن به سبد خرید",
            callback_data=f"addcart:{product_id}",
        )
    ])

    buttons.append([
        InlineKeyboardButton(
            "🔙 بازگشت به محصولات",
            callback_data="products:1",
        )
    ])

    await query.edit_message_text(
        text,
        reply_markup=InlineKeyboardMarkup(buttons),
    )


async def start_product_order(
    query,
    context,
    telegram_id,
    product_id,
):
    data = await api_call(
        api.get_product,
        telegram_id,
        product_id,
    )

    product = unwrap(data, "product")

    if not product:
        await query.message.reply_text(
            "❌ محصول پیدا نشد."
        )
        return

    stock = int(product.get("stock_quantity") or 0)

    if stock <= 0:
        await query.message.reply_text(
            "❌ این محصول موجود نیست."
        )
        return

    context.user_data["flow"] = {
        "type": "order",
        "step": "quantity",
        "product_id": product_id,
        "product_name": product.get("name", "محصول"),
        "price": product.get("price", 0),
        "stock": stock,
    }

    await query.message.reply_text(
        f"🛒 ثبت سفارش: {product.get('name')}\n\n"
        f"💰 قیمت واحد: {format_amount(product.get('price'))} تومان\n"
        f"📦 موجودی: {stock}\n\n"
        "لطفاً تعداد موردنظر را به‌صورت عدد ارسال کنید.\n\n"
        "برای لغو: /cancel"
    )


# ==================================================
# ORDERS
# ==================================================

def format_order_item(order):
    return (
        f"🧾 سفارش {get_order_number(order)}\n"
        f"💰 مبلغ: {format_amount(order.get('total_amount'))} تومان\n"
        f"📌 وضعیت: {order_status_label(order)}\n"
        f"💳 پرداخت: {payment_status_label(order.get('payment_status'))}"
    )


async def show_orders(
    update,
    telegram_id,
    page=1,
    query=None,
):
    data = await api_call(
        api.get_my_orders,
        telegram_id,
        page,
        LIST_PAGE_SIZE,
    )

    orders = data.get("orders") or []
    current_page, total_pages, total = get_pagination(
        data,
        page,
    )

    if not orders:
        text = "🛒 هنوز سفارشی ثبت نکرده‌اید."

        if query:
            await safe_edit(query, text, main_menu())
        else:
            await update.effective_message.reply_text(
                text,
                reply_markup=main_menu(),
            )
        return

    lines = [
        "🛒 سفارش‌های من",
        "",
        f"تعداد کل سفارش‌ها: {total}",
        "",
    ]

    order_buttons = []

    for order in orders:
        order_number = get_order_number(order)

        lines.extend([
            format_order_item(order),
            "",
        ])

        order_buttons.append([
            InlineKeyboardButton(
                f"🧾 جزئیات سفارش {order_number}",
                callback_data=f"order:{order_number}",
            )
        ])

    keyboard = (
        order_buttons
        + pagination_keyboard(
            current_page,
            total_pages,
            "orders",
        )
    )

    markup = InlineKeyboardMarkup(keyboard)
    text = "\n".join(lines)

    if query:
        await safe_edit(query, text, markup)
    else:
        await update.effective_message.reply_text(
            text,
            reply_markup=markup,
        )


async def show_order_details(
    query,
    telegram_id,
    order_number,
):
    data = await api_call(
        api.get_order,
        telegram_id,
        order_number,
    )

    order = unwrap(data, "order")

    if not order:
        await query.message.reply_text(
            "❌ سفارش موردنظر پیدا نشد."
        )
        return

    lines = [
        f"🧾 جزئیات سفارش {get_order_number(order)}",
        "",
        f"💰 مبلغ کل: {format_amount(order.get('total_amount'))} تومان",
        f"📌 وضعیت: {order_status_label(order)}",
        f"💳 پرداخت: {payment_status_label(order.get('payment_status'))}",
        "",
        "📦 محصولات:",
        "",
    ]

    items = order.get("items") or []

    for item in items:
        lines.extend([
            (
                f"• {item.get('product_name') or 'محصول'}"
                f" × {item.get('quantity', 0)}"
            ),
            f"  مبلغ: {format_amount(item.get('subtotal'))} تومان",
        ])

    if not items:
        lines.append("اطلاعات محصولات سفارش در دسترس نیست.")

    buttons = []

    if order.get("payment_status") in (
        "awaiting_receipt",
        "rejected",
    ):
        buttons.append([
            InlineKeyboardButton(
                "📸 ارسال رسید پرداخت",
                callback_data=f"receipt:{get_order_number(order)}",
            )
        ])

    buttons.extend([
        [
            InlineKeyboardButton(
                "🔙 بازگشت به سفارش‌ها",
                callback_data="orders:1",
            )
        ],
        [
            InlineKeyboardButton(
                "🏠 منوی اصلی",
                callback_data="menu",
            )
        ],
    ])

    await query.edit_message_text(
        "\n".join(lines),
        reply_markup=InlineKeyboardMarkup(buttons),
    )

# ==================================================
# SHIPPING TRACKING
# ==================================================

def format_shipping_datetime(value):
    if not value:
        return "ثبت نشده"

    try:
        from datetime import datetime

        dt = datetime.fromisoformat(
            str(value).replace("Z", "+00:00")
        )

        return dt.strftime("%Y-%m-%d  %H:%M")

    except (TypeError, ValueError):
        return str(value)


async def show_my_shipments(
    query,
    telegram_id,
):
    data = await api_call(
        api.get_my_shipments,
        telegram_id,
    )

    shipments = data.get("shipments") or []

    if not shipments:
        await safe_edit(
            query,
            "🚚 پیگیری ارسال سفارش‌ها\n\n"
            "هنوز اطلاعات مرسوله‌ای برای سفارش‌های شما ثبت نشده است.",
            InlineKeyboardMarkup([
                [
                    InlineKeyboardButton(
                        "🧾 سفارش‌های من",
                        callback_data="orders",
                    )
                ],
                [
                    InlineKeyboardButton(
                        "🏠 منوی اصلی",
                        callback_data="menu",
                    )
                ],
            ]),
        )
        return

    lines = [
        "🚚 وضعیت ارسال سفارش‌های من",
        "",
        "برای مشاهده جزئیات هر مرسوله، سفارش موردنظر را انتخاب کنید.",
        "",
    ]

    buttons = []

    for shipment in shipments:
        order_number = str(
            shipment.get("order_number") or "-"
        )

        status_label = (
            shipment.get("status_label") or "نامشخص"
        )

        lines.extend([
            f"🧾 سفارش: {order_number}",
            f"📌 وضعیت ارسال: {status_label}",
            "",
        ])

        buttons.append([
            InlineKeyboardButton(
                f"🔎 پیگیری سفارش {order_number}",
                callback_data=f"shipment:{order_number}",
            )
        ])

    buttons.extend([
        [
            InlineKeyboardButton(
                "🔄 بروزرسانی",
                callback_data="shipments",
            )
        ],
        [
            InlineKeyboardButton(
                "🏠 منوی اصلی",
                callback_data="menu",
            )
        ],
    ])

    await safe_edit(
        query,
        "\n".join(lines),
        InlineKeyboardMarkup(buttons),
    )


async def show_shipment_details(
    query,
    telegram_id,
    order_number,
):
    data = await api_call(
        api.get_my_shipments,
        telegram_id,
        order_number,
    )

    shipment = data.get("shipment")

    if not shipment:
        await safe_edit(
            query,
            "❌ اطلاعات مرسوله این سفارش پیدا نشد.",
            InlineKeyboardMarkup([
                [
                    InlineKeyboardButton(
                        "🔙 بازگشت به مرسوله‌ها",
                        callback_data="shipments",
                    )
                ]
            ]),
        )
        return

    status = shipment.get("status_label") or "نامشخص"

    lines = [
        f"🚚 وضعیت ارسال سفارش {order_number}",
        "",
        f"📌 وضعیت فعلی: {status}",
        "",
        "📦 اطلاعات حمل‌ونقل",
        "",
        f"روش ارسال: {shipment.get('shipping_method') or 'ثبت نشده'}",
        f"شرکت حمل‌ونقل: {shipment.get('provider') or 'ثبت نشده'}",
        f"کد رهگیری: {shipment.get('tracking_number') or 'ثبت نشده'}",
        f"هزینه ارسال: {format_amount(shipment.get('shipping_cost'))} تومان",
        "",
        "🕒 زمان‌بندی",
        "",
        f"تحویل به حمل‌ونقل: {format_shipping_datetime(shipment.get('shipped_at'))}",
        f"زمان تخمینی تحویل: {format_shipping_datetime(shipment.get('estimated_delivery_at'))}",
        f"زمان تحویل نهایی: {format_shipping_datetime(shipment.get('delivered_at'))}",
        "",
        "📋 تاریخچه وضعیت ارسال",
        "",
    ]

    history = shipment.get("history") or []

    if history:
        for event in history[-10:]:
            event_status = (
                event.get("new_status_label")
                or event.get("new_status")
                or "به‌روزرسانی اطلاعات"
            )

            event_date = format_shipping_datetime(
                event.get("created_at")
            )

            lines.append(f"• {event_status}")
            lines.append(f"  🕒 {event_date}")

            description = event.get("description")

            if description:
                lines.append(f"  توضیحات: {description}")

            lines.append("")

    else:
        lines.append("تاریخچه‌ای ثبت نشده است.")

    buttons = [
        [
            InlineKeyboardButton(
                "🔄 بروزرسانی وضعیت",
                callback_data=f"shipment:{order_number}",
            )
        ],
        [
            InlineKeyboardButton(
                "🔙 بازگشت به مرسوله‌ها",
                callback_data="shipments",
            )
        ],
        [
            InlineKeyboardButton(
                "🏠 منوی اصلی",
                callback_data="menu",
            )
        ],
    ]

    await safe_edit(
        query,
        "\n".join(lines),
        InlineKeyboardMarkup(buttons),
    )

# ==================================================
# CUSTOMER ACCOUNT
# ==================================================

def account_keyboard():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "✏️ تغییر نام",
                callback_data="account:name",
            )
        ],
        [
            InlineKeyboardButton(
                "📍 مدیریت آدرس",
                callback_data="account:address",
            )
        ],
        [
            InlineKeyboardButton(
                "🏠 منوی اصلی",
                callback_data="menu",
            )
        ],
    ])


async def show_account(query, telegram_id):

    data = await api_call(
        api.get_me,
        telegram_id,
    )

    customer = unwrap(data, "customer")

    if not customer:
        await query.message.reply_text(
            "اطلاعات حساب دریافت نشد."
        )
        return

    text = (
        "👤 حساب کاربری من\n\n"
        f"نام: {customer.get('full_name') or '-'}\n"
        f"شماره تلفن: {customer.get('phone') or '-'}\n"
        f"آدرس: {customer.get('address') or 'ثبت نشده'}\n\n"
        "برای تغییر اطلاعات یکی از گزینه‌ها را انتخاب کنید."
    )

    await safe_edit(
        query,
        text,
        account_keyboard(),
    )


async def start_account_edit(query, context, field):

    if field == "name":
        context.user_data["flow"] = {
            "type": "account",
            "field": "full_name",
        }

        message = (
            "✏️ لطفاً نام جدید خود را ارسال کنید.\n\n"
            "نام باید بین ۱ تا ۱۲۰ کاراکتر باشد."
        )

    else:
        context.user_data["flow"] = {
            "type": "account",
            "field": "address",
        }

        message = (
            "📍 لطفاً آدرس جدید خود را ارسال کنید.\n\n"
            "برای پاک کردن آدرس فعلی، عبارت «حذف آدرس» را بفرستید."
        )

    await query.message.reply_text(message)


# ==================================================
# SHOPPING CART
# ==================================================

def cart_keyboard(items):

    buttons = []

    for item in items:
        product_id = item["product_id"]
        quantity = item["quantity"]

        buttons.append([
            InlineKeyboardButton(
                f"➖",
                callback_data=f"cartdec:{product_id}",
            ),
            InlineKeyboardButton(
                f"{quantity} عدد",
                callback_data="noop",
            ),
            InlineKeyboardButton(
                "➕",
                callback_data=f"cartinc:{product_id}",
            ),
        ])

        buttons.append([
            InlineKeyboardButton(
                "🗑 حذف محصول",
                callback_data=f"cartremove:{product_id}",
            )
        ])

    if items:
        buttons.append([
            InlineKeyboardButton(
                "✅ ثبت سفارش سبد خرید",
                callback_data="checkout",
            )
        ])

        buttons.append([
            InlineKeyboardButton(
                "🗑 خالی کردن سبد",
                callback_data="cartclear",
            )
        ])

    buttons.append([
        InlineKeyboardButton(
            "🏠 منوی اصلی",
            callback_data="menu",
        )
    ])

    return InlineKeyboardMarkup(buttons)


async def show_cart(query, telegram_id):

    data = await api_call(
        api.get_cart,
        telegram_id,
    )

    items = data.get("items") or []

    if not items:
        await safe_edit(
            query,
            "🛒 سبد خرید شما خالی است.",
            InlineKeyboardMarkup([
                [
                    InlineKeyboardButton(
                        "📦 مشاهده محصولات",
                        callback_data="products",
                    )
                ],
                [
                    InlineKeyboardButton(
                        "🏠 منوی اصلی",
                        callback_data="menu",
                    )
                ],
            ]),
        )
        return

    lines = [
        "🛒 سبد خرید شما",
        "",
    ]

    for index, item in enumerate(items, start=1):
        lines.extend([
            f"{index}. {item['product_name']}",
            f"   تعداد: {item['quantity']}",
            f"   قیمت واحد: {format_amount(item['unit_price'])} تومان",
            f"   جمع: {format_amount(item['subtotal'])} تومان",
            "",
        ])

    lines.append(
        f"💰 مبلغ کل: {format_amount(data.get('total_amount'))} تومان"
    )

    await safe_edit(
        query,
        "\n".join(lines),
        cart_keyboard(items),
    )


async def add_product_to_cart(
    query,
    telegram_id,
    product_id,
):

    await api_call(
        api.add_to_cart,
        telegram_id,
        product_id,
        1,
    )

    await query.message.reply_text(
        "✅ محصول به سبد خرید اضافه شد.",
        reply_markup=main_menu(),
    )


async def change_cart_quantity(
    query,
    telegram_id,
    product_id,
    change,
):

    data = await api_call(
        api.get_cart,
        telegram_id,
    )

    item = next(
        (
            item for item in data.get("items", [])
            if item["product_id"] == product_id
        ),
        None,
    )

    if not item:
        raise RuntimeError("محصول در سبد خرید پیدا نشد.")

    quantity = item["quantity"] + change

    await api_call(
        api.update_cart_item,
        telegram_id,
        product_id,
        quantity,
    )

    await show_cart(query, telegram_id)


async def remove_cart_product(
    query,
    telegram_id,
    product_id,
):

    await api_call(
        api.remove_cart_item,
        telegram_id,
        product_id,
    )

    await show_cart(query, telegram_id)


async def start_cart_checkout(
    query,
    context,
    telegram_id,
):

    data = await api_call(
        api.get_cart,
        telegram_id,
    )

    items = data.get("items") or []

    if not items:
        await query.message.reply_text(
            "سبد خرید شما خالی است."
        )
        return

    context.user_data["flow"] = {
        "type": "order_description",
        "products": [
            {
                "product_id": item["product_id"],
                "quantity": item["quantity"],
            }
            for item in items
        ],
        "clear_cart_after_order": True,
    }

    await query.message.reply_text(
        "📝 توضیحات سفارش\n\n"
        "اگر برای محصولات توضیحی دارید، اینجا بنویسید.\n"
        "مثلاً رنگ، سایز یا مدل موردنظر.\n\n"
        "اگر توضیحی ندارید، دکمه «بدون توضیحات» را بزنید.",
        reply_markup=InlineKeyboardMarkup([
            [
                InlineKeyboardButton(
                    "⏭ بدون توضیحات",
                    callback_data="skip_description",
                )
            ],
            [
                InlineKeyboardButton(
                    "❌ لغو",
                    callback_data="menu",
                )
            ],
        ]),
    )


# ==================================================
# PAYMENT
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
        "تصویر رسید پرداخت را ارسال کنید."
    )


async def select_receipt_order(
    query,
    context,
    order_number,
):
    context.user_data["awaiting_receipt_order"] = order_number

    await query.message.reply_text(
        f"📸 لطفاً تصویر رسید پرداخت سفارش {order_number} را ارسال کنید."
    )


async def receipt_handler(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    telegram_id = update.effective_user.id
    order_number = context.user_data.get("awaiting_receipt_order")

    if not order_number:
        try:
            data = await api_call(
                api.get_my_orders,
                telegram_id,
                1,
                50,
            )

            pending = [
                order for order in data.get("orders", [])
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
                    for order in pending[:20]
                ]

                await update.message.reply_text(
                    "برای ارسال رسید، ابتدا سفارش موردنظر را انتخاب کنید. "
                    "سپس تصویر را دوباره ارسال کنید.",
                    reply_markup=InlineKeyboardMarkup(buttons),
                )
                return

            else:
                await update.message.reply_text(
                    "❌ سفارش منتظر رسید پرداخت پیدا نشد."
                )
                return

        except Exception:
            logger.exception("Pending order lookup failed")
            await update.message.reply_text(
                "❌ دریافت اطلاعات سفارش ناموفق بود."
            )
            return

    try:
        photo = update.message.photo[-1]

        if photo.file_size and photo.file_size > MAX_RECEIPT_SIZE:
            await update.message.reply_text(
                "❌ حجم تصویر بیشتر از حد مجاز است. "
                "لطفاً تصویر کوچک‌تری ارسال کنید."
            )
            return

        telegram_file = await photo.get_file()
        image_bytes = bytes(
            await telegram_file.download_as_bytearray()
        )

        await api_call(
            api.upload_receipt,
            telegram_id,
            order_number,
            image_bytes,
        )

        context.user_data.pop("awaiting_receipt_order", None)

        await update.message.reply_text(
            "✅ رسید شما با موفقیت ارسال شد.\n\n"
            f"🧾 شماره سفارش: {order_number}\n"
            "⏳ رسید در انتظار بررسی مدیر فروشگاه است.",
            reply_markup=main_menu(),
        )

    except Exception as exc:
        logger.exception("Receipt upload failed")

        await update.message.reply_text(
            f"❌ ارسال رسید ناموفق بود:\n{exc}\n\n"
            "لطفاً دوباره تلاش کنید."
        )


# ==================================================
# ORDER CREATION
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

    value = (update.message.text or "").strip()
    telegram_id = update.effective_user.id

    # ------------------------------------------
    # Account editing
    # ------------------------------------------

    if flow.get("type") == "account":

        field = flow.get("field")

        if field == "full_name":
            if not value or len(value) > 120:
                await update.message.reply_text(
                    "نام واردشده معتبر نیست. دوباره تلاش کنید."
                )
                return

            result = await api_call(
                api.update_profile,
                telegram_id,
                full_name=value,
            )

        elif field == "address":
            address = (
                "" if value == "حذف آدرس"
                else value
            )

            result = await api_call(
                api.update_profile,
                telegram_id,
                address=address,
            )

        else:
            context.user_data.pop("flow", None)
            return

        context.user_data.pop("flow", None)

        customer = unwrap(result, "customer") or {}

        await update.message.reply_text(
            "✅ اطلاعات حساب شما به‌روزرسانی شد.\n\n"
            f"نام: {customer.get('full_name', '-')}\n"
            f"آدرس: {customer.get('address') or 'ثبت نشده'}",
            reply_markup=main_menu(),
        )
        return

    # ------------------------------------------
    # Order description
    # ------------------------------------------

    if flow.get("type") == "order_description":

        if len(value) > 2000:
            await update.message.reply_text(
                "توضیحات نباید بیشتر از ۲۰۰۰ کاراکتر باشد."
            )
            return

        await create_order_from_flow(
            update,
            context,
            telegram_id,
            value,
        )
        return

    # ------------------------------------------
    # Product quantity
    # ------------------------------------------

    if flow.get("type") != "order":
        return

    try:
        quantity = int(value)
    except ValueError:
        await update.message.reply_text(
            "❌ لطفاً تعداد را به‌صورت عدد وارد کنید."
        )
        return

    if quantity <= 0:
        await update.message.reply_text(
            "❌ تعداد باید بیشتر از صفر باشد."
        )
        return

    if quantity > flow["stock"]:
        await update.message.reply_text(
            f"❌ موجودی کافی نیست.\n"
            f"حداکثر تعداد: {flow['stock']}"
        )
        return

    context.user_data["flow"] = {
        "type": "order_description",
        "products": [
            {
                "product_id": flow["product_id"],
                "quantity": quantity,
            }
        ],
        "clear_cart_after_order": False,
    }

    await update.message.reply_text(
        "📝 توضیحات سفارش\n\n"
        "اگر برای محصول توضیحی دارید، بنویسید.\n"
        "مثلاً رنگ، سایز یا مدل موردنظر.\n\n"
        "در غیر این صورت، دکمه زیر را انتخاب کنید.",
        reply_markup=InlineKeyboardMarkup([
            [
                InlineKeyboardButton(
                    "⏭ بدون توضیحات",
                    callback_data="skip_description",
                )
            ],
            [
                InlineKeyboardButton(
                    "❌ لغو",
                    callback_data="menu",
                )
            ],
        ]),
    )


async def create_order_from_flow(
    update,
    context,
    telegram_id,
    description="",
):

    flow = context.user_data.get("flow") or {}

    products = flow.get("products") or []
    clear_cart = flow.get("clear_cart_after_order", False)

    if not products:
        context.user_data.pop("flow", None)

        await update.effective_message.reply_text(
            "❌ اطلاعات سفارش پیدا نشد.",
            reply_markup=main_menu(),
        )
        return

    try:
        result = await api_call(
            api.create_order,
            telegram_id,
            products,
            description,
        )

        order = unwrap(result, "order")

        if not order:
            raise RuntimeError(
                "اطلاعات سفارش از سرور دریافت نشد."
            )

        order_number = get_order_number(order)

        if clear_cart:
            try:
                await api_call(
                    api.clear_cart,
                    telegram_id,
                )
            except Exception:
                logger.exception(
                    "Could not clear cart after successful order."
                )

        context.user_data.pop("flow", None)
        context.user_data["awaiting_receipt_order"] = order_number

        await update.effective_message.reply_text(
            payment_instructions(order),
            reply_markup=order_receipt_keyboard(order_number),
        )

    except Exception as exc:
        logger.exception("Order creation failed")

        context.user_data.pop("flow", None)

        await update.effective_message.reply_text(
            f"❌ ثبت سفارش انجام نشد:\n{exc}\n\n"
            "سبد خرید شما پاک نشده است.",
            reply_markup=main_menu(),
        )


# ==================================================
# CALLBACK HANDLER
# ==================================================

async def button_handler(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    query = update.callback_query

    if query is None:
        return

    # Acknowledge callback immediately.
    try:
        await query.answer()
    except BadRequest as exc:
        logger.warning(
            "Callback could not be answered: %s",
            exc,
        )
        # An expired callback should not execute its action.
        return

    telegram_id = update.effective_user.id
    action = query.data or ""

    try:
        if action == "noop":
            return

        # --------------------------------------
        # Account
        # --------------------------------------

        if action == "account":
            context.user_data.pop("flow", None)

            await show_account(
                query,
                telegram_id,
            )
            return

        if action == "account:name":
            await start_account_edit(
                query,
                context,
                "name",
            )
            return

        if action == "account:address":
            await start_account_edit(
                query,
                context,
                "address",
            )
            return

        # --------------------------------------
        # Shopping Cart
        # --------------------------------------

        if action == "cart":
            await show_cart(
                query,
                telegram_id,
            )
            return

        if action.startswith("addcart:"):
            product_id = int(action.split(":", 1)[1])

            await add_product_to_cart(
                query,
                telegram_id,
                product_id,
            )
            return

        if action.startswith("cartinc:"):
            product_id = int(action.split(":", 1)[1])

            await change_cart_quantity(
                query,
                telegram_id,
                product_id,
                1,
            )
            return

        if action.startswith("cartdec:"):
            product_id = int(action.split(":", 1)[1])

            await change_cart_quantity(
                query,
                telegram_id,
                product_id,
                -1,
            )
            return

        if action.startswith("cartremove:"):
            product_id = int(action.split(":", 1)[1])

            await remove_cart_product(
                query,
                telegram_id,
                product_id,
            )
            return

        if action == "cartclear":
            await api_call(
                api.clear_cart,
                telegram_id,
            )

            await safe_edit(
                query,
                "🛒 سبد خرید شما خالی شد.",
                main_menu(),
            )
            return

        if action == "checkout":
            await start_cart_checkout(
                query,
                context,
                telegram_id,
            )
            return

        # --------------------------------------
        # Optional order description
        # --------------------------------------

        if action == "skip_description":
            await create_order_from_flow(
                update,
                context,
                telegram_id,
                "",
            )
            return

        if action == "menu":
            context.user_data.pop("flow", None)

            await query.edit_message_text(
                "🏠 منوی اصلی\n\n"
                "لطفاً یک بخش را انتخاب کنید:",
                reply_markup=main_menu(),
            )
            return

        if action == "products":
            await show_products(
                update,
                telegram_id,
                page=1,
                query=query,
            )
            return

        if action.startswith("products:"):
            page = max(int(action.split(":", 1)[1]), 1)

            await show_products(
                update,
                telegram_id,
                page=page,
                query=query,
            )
            return

        # --------------------------------------
        # Shipping Tracking
        # --------------------------------------

        if action == "shipments":
            await show_my_shipments(
                query,
                telegram_id,
            )
            return

        if action.startswith("shipment:"):
            order_number = action.split(":", 1)[1]

            await show_shipment_details(
                query,
                telegram_id,
                order_number,
            )
            return

        if action == "orders":
            await show_orders(
                update,
                telegram_id,
                page=1,
                query=query,
            )
            return

        if action.startswith("orders:"):
            page = max(int(action.split(":", 1)[1]), 1)

            await show_orders(
                update,
                telegram_id,
                page=page,
                query=query,
            )
            return

        if action.startswith("product:"):
            product_id = int(action.split(":", 1)[1])

            await show_product(
                query,
                context,
                telegram_id,
                product_id,
            )
            return

        if action.startswith("buy:"):
            product_id = int(action.split(":", 1)[1])

            await start_product_order(
                query,
                context,
                telegram_id,
                product_id,
            )
            return

        if action.startswith("order:"):
            order_number = action.split(":", 1)[1]

            await show_order_details(
                query,
                telegram_id,
                order_number,
            )
            return

        if action.startswith("receipt:"):
            order_number = action.split(":", 1)[1]

            await select_receipt_order(
                query,
                context,
                order_number,
            )
            return

    except Exception:
        logger.exception(
            "Callback handler failed: %s",
            action,
        )

        if query.message:
            await query.message.reply_text(
                "❌ انجام عملیات ناموفق بود. لطفاً دوباره تلاش کنید."
            )


# ==================================================
# PAYMENT NOTIFICATIONS
# ==================================================

async def payment_notifications_job(
    context: ContextTypes.DEFAULT_TYPE,
):
    try:
        data = await api_call(
            api.get_payment_notifications
        )

        for notification in data.get("notifications", []):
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
                    "📦 سفارش شما وارد مرحله پردازش شده است."
                )
                keyboard = main_menu()

            elif payment_status == "rejected":
                message = (
                    "❌ رسید پرداخت شما تأیید نشد.\n\n"
                    f"🧾 شماره سفارش: {order_number}\n"
                    "لطفاً رسید صحیح را مجدداً ارسال کنید."
                )
                keyboard = order_receipt_keyboard(order_number)

            else:
                continue

            try:
                await context.bot.send_message(
                    chat_id=int(telegram_id),
                    text=message,
                    reply_markup=keyboard,
                )

                await api_call(
                    api.acknowledge_payment_notification,
                    order_id,
                )

            except Exception:
                logger.exception(
                    "Payment notification failed for order %s",
                    order_number,
                )

    except Exception:
        logger.exception("Payment notifications job failed")


# ==================================================
# CUSTOMER NOTIFICATIONS
# ==================================================

async def customer_notifications_job(
    context: ContextTypes.DEFAULT_TYPE,
):
    try:
        result = await api_call(
            api.get_customer_notifications
        )

        for notification in result.get("notifications", []):
            telegram_id = notification.get("telegram_id")
            account_id = notification.get("account_id")
            full_name = notification.get("full_name", "مشتری")
            status = notification.get("status")

            if not telegram_id or not account_id:
                continue

            if status == "active":
                message = (
                    "🎉 درخواست عضویت شما تأیید شد!\n\n"
                    f"👤 نام: {full_name}\n\n"
                    "اکنون می‌توانید محصولات را مشاهده و سفارش ثبت کنید."
                )
                keyboard = main_menu()

            elif status == "rejected":
                message = (
                    "❌ درخواست عضویت شما تأیید نشد.\n\n"
                    "برای اطلاعات بیشتر با پشتیبانی فروشگاه تماس بگیرید."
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
                    account_id,
                )

            except Exception:
                logger.exception(
                    "Customer notification failed: %s",
                    telegram_id,
                )

    except Exception:
        logger.exception("Customer notifications job failed")


# ==================================================
# ORDER EXPIRATION
# ==================================================

async def expire_orders_job(
    context: ContextTypes.DEFAULT_TYPE,
):
    try:
        result = await api_call(
            api.expire_orders
        )

        for order in result.get("expired_orders", []):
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
                        "❌ سفارش به‌صورت خودکار لغو شد."
                    ),
                    reply_markup=main_menu(),
                )

            except Exception:
                logger.exception(
                    "Expiration notification failed: %s",
                    order_number,
                )

    except Exception:
        logger.exception("Order expiration job failed")


# ==================================================
# CANCEL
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
# ERROR HANDLER
# ==================================================

async def error_handler(
    update: object,
    context: ContextTypes.DEFAULT_TYPE,
):
    logger.error(
        "Unhandled Telegram update error",
        exc_info=context.error,
    )


# ==================================================
# MAIN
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

    application.add_error_handler(error_handler)

    if application.job_queue is None:
        raise RuntimeError(
            "JobQueue unavailable. Install "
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
        customer_notifications_job,
        interval=15,
        first=8,
        name="telegram-customer-notifications",
    )

    logger.info("ShopPilot Customer Bot started.")

    application.run_polling(
        drop_pending_updates=True,
    )


if __name__ == "__main__":
    main()
