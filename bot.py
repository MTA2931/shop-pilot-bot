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

if not TELEGRAM_BOT_TOKEN:
    raise RuntimeError("TELEGRAM_BOT_TOKEN is missing!")


logger = logging.getLogger(__name__)


# --------------------------------------------------
# Menus
# --------------------------------------------------

def main_menu():

    keyboard = [
        [
            InlineKeyboardButton(
                "📦 مشاهده محصولات",
                callback_data="products"
            )
        ],
        [
            InlineKeyboardButton(
                "🛒 سفارش‌های من",
                callback_data="orders"
            )
        ],
    ]

    return InlineKeyboardMarkup(keyboard)


def contact_keyboard():

    keyboard = [
        [
            KeyboardButton(
                "📱 ارسال شماره تلفن",
                request_contact=True
            )
        ]
    ]

    return ReplyKeyboardMarkup(
        keyboard,
        resize_keyboard=True,
        one_time_keyboard=True
    )


async def send_menu(message):

    await message.reply_text(
        "سلام! 👋\n\n"
        "به فروشگاه خوش آمدید.\n"
        "از منوی زیر می‌توانید محصولات را مشاهده "
        "و سفارش خود را ثبت کنید.",
        reply_markup=main_menu()
    )


# --------------------------------------------------
# Start
# --------------------------------------------------

async def start(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    context.user_data.clear()

    await update.message.reply_text(
        "سلام! 👋\n\n"
        "برای استفاده از ربات فروشگاه، "
        "لطفاً شماره تلفن خود را با دکمه زیر ارسال کنید.\n\n"
        "شماره تلفن فقط برای شناسایی حساب مشتری "
        "و ثبت سفارش استفاده می‌شود.",
        reply_markup=contact_keyboard()
    )


# --------------------------------------------------
# Registration
# --------------------------------------------------

async def contact_handler(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    contact = update.message.contact
    user = update.effective_user

    if not contact:
        return

    # فقط اجازه ارسال شماره متعلق به خود کاربر
    if contact.user_id != user.id:
        await update.message.reply_text(
            "⛔ لطفاً شماره تلفن متعلق به حساب تلگرام خودتان "
            "را ارسال کنید."
        )
        return

    phone = contact.phone_number
    full_name = user.full_name.strip()

    try:

        result = api.register_customer(
            telegram_id=user.id,
            phone=phone,
            full_name=full_name
        )

        status = result.get("status", "active")

        if status == "pending":

            await update.message.reply_text(
                "⏳ درخواست اتصال حساب شما ثبت شد.\n\n"
                "برای دسترسی به حساب قبلی، "
                "باید درخواست توسط مدیر فروشگاه بررسی شود.",
                reply_markup=ReplyKeyboardRemove()
            )
            return

        if status == "rejected":

            await update.message.reply_text(
                "❌ درخواست اتصال حساب شما تأیید نشد.\n"
                "لطفاً با پشتیبانی فروشگاه تماس بگیرید.",
                reply_markup=ReplyKeyboardRemove()
            )
            return

        context.user_data["registered"] = True

        customer = result.get("customer", {})

        await update.message.reply_text(
            "✅ حساب شما با موفقیت شناسایی شد!\n\n"
            f"👤 نام: {customer.get('full_name', full_name)}\n"
            "اکنون می‌توانید از امکانات فروشگاه استفاده کنید.",
            reply_markup=ReplyKeyboardRemove()
        )

        await send_menu(update.message)

    except Exception as exc:

        logger.exception("Registration error")

        await update.message.reply_text(
            f"❌ ثبت‌نام انجام نشد:\n{exc}",
            reply_markup=ReplyKeyboardRemove()
        )


# --------------------------------------------------
# Products
# --------------------------------------------------

async def show_products(
    update: Update,
    telegram_id: int,
    message=None
):

    target = message or update.effective_message

    data = api.get_products(telegram_id)

    products = data.get("products", [])

    if not products:

        await target.reply_text(
            "📦 در حال حاضر محصولی برای نمایش وجود ندارد."
        )
        return

    buttons = []

    for product in products[:20]:

        if product.get("is_out_of_stock"):
            continue

        buttons.append([
            InlineKeyboardButton(
                f"{product['name']} | "
                f"{product['price']:,} تومان",
                callback_data=f"product:{product['id']}"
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
            callback_data="menu"
        )
    ])

    await target.reply_text(
        "📦 محصولات موجود فروشگاه:\n\n"
        "برای مشاهده و ثبت سفارش، محصول موردنظر را انتخاب کنید:",
        reply_markup=InlineKeyboardMarkup(buttons)
    )


# --------------------------------------------------
# Product details
# --------------------------------------------------

async def show_product(
    query,
    context: ContextTypes.DEFAULT_TYPE,
    telegram_id: int,
    product_id: int
):

    product = api.get_product(
        telegram_id,
        product_id
    )

    stock = product.get("stock_quantity", 0)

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
        f"💰 قیمت: {product['price']:,} تومان\n"
        f"📊 موجودی: {stock}\n\n"
        "لطفاً تعداد موردنظر را ارسال کنید:"
    )


# --------------------------------------------------
# Orders
# --------------------------------------------------

async def show_orders(
    update: Update,
    telegram_id: int
):

    data = api.get_my_orders(telegram_id)

    orders = data.get("orders", [])

    if not orders:

        await update.effective_message.reply_text(
            "🛒 هنوز سفارشی ثبت نکرده‌اید."
        )
        return

    lines = ["🛒 سفارش‌های شما:\n"]

    for order in orders[:15]:

        lines.append(
            f"🧾 شماره سفارش: {order['order_number']}\n"
            f"💰 مبلغ: {order['total_amount']:,} تومان\n"
            f"📌 وضعیت: {order['status_label']}\n"
        )

    await update.effective_message.reply_text(
        "\n".join(lines)
    )


# --------------------------------------------------
# Callback handler
# --------------------------------------------------

async def button_handler(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    query = update.callback_query
    await query.answer()

    telegram_id = update.effective_user.id
    action = query.data

    try:

        if action == "menu":

            context.user_data.pop("flow", None)

            await query.message.reply_text(
                "منوی اصلی:",
                reply_markup=main_menu()
            )

        elif action == "products":

            await show_products(
                update,
                telegram_id,
                query.message
            )

        elif action == "orders":

            await show_orders(
                update,
                telegram_id
            )

        elif action.startswith("product:"):

            product_id = int(action.split(":", 1)[1])

            await show_product(
                query,
                context,
                telegram_id,
                product_id
            )

    except Exception as exc:

        logger.exception("Button handler error")

        await query.message.reply_text(
            f"❌ خطا در انجام عملیات:\n{exc}"
        )


# --------------------------------------------------
# Text handler
# --------------------------------------------------

async def text_handler(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    flow = context.user_data.get("flow")

    if not flow:

        await update.message.reply_text(
            "لطفاً از منوی اصلی یک گزینه انتخاب کنید.",
            reply_markup=main_menu()
        )
        return

    value = update.message.text.strip()

    if flow["type"] == "order":

        if flow["step"] == "quantity":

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

                result = api.create_order(
                    telegram_id,
                    products=[
                        {
                            "product_id": flow["product_id"],
                            "quantity": quantity,
                        }
                    ]
                )

                context.user_data.pop("flow", None)

                await update.message.reply_text(
                    "🎉 سفارش شما با موفقیت ثبت شد!\n\n"
                    f"🧾 شماره سفارش: {result.get('order_number', '-')}\n"
                    f"📦 محصول: {flow['product_name']}\n"
                    f"🔢 تعداد: {quantity}\n"
                    f"💰 مبلغ: "
                    f"{result.get('total_amount', 0):,} تومان\n"
                    f"📌 وضعیت: "
                    f"{result.get('status_label', '-')}\n\n"
                    "برای پیگیری سفارش، از بخش «سفارش‌های من» استفاده کنید.",
                    reply_markup=main_menu()
                )

            except Exception as exc:

                logger.exception("Order creation error")

                context.user_data.pop("flow", None)

                await update.message.reply_text(
                    f"❌ ثبت سفارش انجام نشد:\n{exc}",
                    reply_markup=main_menu()
                )


# --------------------------------------------------
# Cancel
# --------------------------------------------------

async def cancel(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    context.user_data.pop("flow", None)

    await update.message.reply_text(
        "عملیات لغو شد.",
        reply_markup=main_menu()
    )


# --------------------------------------------------
# Main
# --------------------------------------------------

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
            contact_handler
        )
    )

    application.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            text_handler
        )
    )

    logger.info("ShopPilot Customer Bot started.")

    application.run_polling()


if __name__ == "__main__":
    main()