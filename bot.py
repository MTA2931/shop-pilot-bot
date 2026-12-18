
import logging

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

from config import (
    TELEGRAM_BOT_TOKEN,
    ALLOWED_TELEGRAM_USER_IDS,
)
from api_client import api


logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)

logger = logging.getLogger(__name__)


# --------------------------------------------------
# Menu
# --------------------------------------------------

def main_menu():

    keyboard = [
        [
            InlineKeyboardButton("📦 محصولات", callback_data="products"),
            InlineKeyboardButton("🛒 سفارش‌ها", callback_data="orders"),
        ],
        [
            InlineKeyboardButton("👥 مشتریان", callback_data="customers"),
            InlineKeyboardButton("➕ مشتری جدید", callback_data="new_customer"),
        ],
        [
            InlineKeyboardButton(
                "📝 ثبت سفارش جدید",
                callback_data="new_order"
            )
        ],
    ]

    return InlineKeyboardMarkup(keyboard)


def authorized(update: Update):

    user = update.effective_user

    return (
        user is not None
        and user.id in ALLOWED_TELEGRAM_USER_IDS
    )


async def send_menu(update: Update):

    await update.effective_message.reply_text(
        "سلام! 👋\n\n"
        "به ربات مدیریت فروشگاه ShopPilot خوش آمدید.\n\n"
        "لطفاً یکی از گزینه‌های زیر را انتخاب کنید:",
        reply_markup=main_menu()
    )


# --------------------------------------------------
# Start
# --------------------------------------------------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):

    if not authorized(update):
        await update.message.reply_text("⛔ دسترسی غیرمجاز.")
        return

    context.user_data.pop("flow", None)

    await send_menu(update)


# --------------------------------------------------
# Products
# --------------------------------------------------

async def show_products(update: Update):

    data = api.get_products()
    products = data["products"]

    if not products:
        text = "📦 هنوز محصولی ثبت نشده است."

    else:
        lines = ["📦 محصولات فروشگاه:\n"]

        for product in products[:15]:

            stock = product["stock_quantity"]

            lines.append(
                f"🔹 {product['name']}\n"
                f"🆔 شناسه: {product['id']}\n"
                f"💰 قیمت: {product['price']:,} تومان\n"
                f"📊 موجودی: {stock}\n"
                f"🏷 کد: {product['sku']}\n"
            )

        text = "\n".join(lines)

    await update.effective_message.reply_text(text)


# --------------------------------------------------
# Customers
# --------------------------------------------------

async def show_customers(update: Update):

    data = api.get_customers()
    customers = data["customers"]

    if not customers:
        text = "👥 هنوز مشتری ثبت نشده است."

    else:
        lines = ["👥 مشتریان فروشگاه:\n"]

        for customer in customers[:15]:

            lines.append(
                f"🔹 {customer['full_name']}\n"
                f"🆔 شناسه: {customer['id']}\n"
                f"📞 تلفن: {customer['phone'] or '-'}\n"
                f"📦 سفارش‌ها: {customer['total_orders']}\n"
            )

        text = "\n".join(lines)

    await update.effective_message.reply_text(text)


# --------------------------------------------------
# Orders
# --------------------------------------------------

async def show_orders(update: Update):

    data = api.get_orders()
    orders = data["orders"]

    if not orders:
        text = "🛒 هنوز سفارشی ثبت نشده است."

    else:
        lines = ["🛒 سفارش‌های فروشگاه:\n"]

        for order in orders[:15]:

            lines.append(
                f"🔹 سفارش {order['order_number']}\n"
                f"👤 مشتری: {order['customer_name'] or '-'}\n"
                f"💰 مبلغ: {order['total_amount']:,} تومان\n"
                f"📌 وضعیت: {order['status_label']}\n"
                f"🆔 شناسه: {order['id']}\n"
            )

        text = "\n".join(lines)

    await update.effective_message.reply_text(text)


# --------------------------------------------------
# Callback buttons
# --------------------------------------------------

async def button_handler(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    query = update.callback_query

    if not authorized(update):
        await query.answer("دسترسی غیرمجاز", show_alert=True)
        return

    await query.answer()

    action = query.data

    if action == "menu":

        context.user_data.pop("flow", None)

        await query.message.reply_text(
            "منوی اصلی:",
            reply_markup=main_menu()
        )

    elif action == "products":

        try:
            await show_products(update)
        except Exception as exc:
            logger.exception("Products error")
            await query.message.reply_text(f"خطا: {exc}")

    elif action == "customers":

        try:
            await show_customers(update)
        except Exception as exc:
            logger.exception("Customers error")
            await query.message.reply_text(f"خطا: {exc}")

    elif action == "orders":

        try:
            await show_orders(update)
        except Exception as exc:
            logger.exception("Orders error")
            await query.message.reply_text(f"خطا: {exc}")

    elif action == "new_customer":

        context.user_data["flow"] = {
            "type": "customer",
            "step": "name",
        }

        await query.message.reply_text(
            "👤 نام و نام خانوادگی مشتری جدید را وارد کنید:"
        )

    elif action == "new_order":

        try:
            customers = api.get_customers()["customers"]

            if not customers:
                await query.message.reply_text(
                    "ابتدا باید حداقل یک مشتری ثبت کنید."
                )
                return

            lines = ["👥 مشتری موردنظر را انتخاب کنید.\n"]

            for customer in customers[:20]:
                lines.append(
                    f"ID: {customer['id']} | "
                    f"{customer['full_name']}"
                )

            context.user_data["flow"] = {
                "type": "order",
                "step": "customer",
            }

            await query.message.reply_text(
                "\n".join(lines)
                + "\n\nشناسه مشتری را ارسال کنید:"
            )

        except Exception as exc:
            logger.exception("New order error")
            await query.message.reply_text(f"خطا: {exc}")


# --------------------------------------------------
# Text input: Customer and Order creation
# --------------------------------------------------

async def text_handler(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not authorized(update):
        await update.message.reply_text("⛔ دسترسی غیرمجاز.")
        return

    flow = context.user_data.get("flow")

    if not flow:
        await update.message.reply_text(
            "از منوی اصلی یک گزینه انتخاب کنید.",
            reply_markup=main_menu()
        )
        return

    value = update.message.text.strip()

    try:

        # ------------------------------------------
        # New customer
        # ------------------------------------------

        if flow["type"] == "customer":

            if flow["step"] == "name":

                if not value or len(value) > 120:
                    await update.message.reply_text(
                        "نام مشتری معتبر نیست. دوباره وارد کنید:"
                    )
                    return

                flow["full_name"] = value
                flow["step"] = "phone"

                await update.message.reply_text(
                    "📞 شماره تلفن مشتری را وارد کنید.\n"
                    "برای رد کردن، - ارسال کنید."
                )

            elif flow["step"] == "phone":

                flow["phone"] = None if value == "-" else value
                flow["step"] = "address"

                await update.message.reply_text(
                    "📍 آدرس مشتری را وارد کنید.\n"
                    "برای رد کردن، - ارسال کنید."
                )

            elif flow["step"] == "address":

                address = None if value == "-" else value

                result = api.create_customer({
                    "full_name": flow["full_name"],
                    "phone": flow["phone"],
                    "address": address,
                })

                context.user_data.pop("flow", None)

                customer = result

                await update.message.reply_text(
                    "✅ مشتری با موفقیت ایجاد شد!\n\n"
                    f"👤 نام: {customer['full_name']}\n"
                    f"🆔 شناسه: {customer['id']}\n"
                    f"📞 تلفن: {customer['phone'] or '-'}",
                    reply_markup=main_menu()
                )

        # ------------------------------------------
        # New order
        # ------------------------------------------

        elif flow["type"] == "order":

            if flow["step"] == "customer":

                try:
                    customer_id = int(value)
                except ValueError:
                    await update.message.reply_text(
                        "شناسه مشتری باید عدد باشد."
                    )
                    return

                flow["customer_id"] = customer_id
                flow["step"] = "product"

                products = api.get_products()["products"]

                lines = ["📦 محصول موردنظر را انتخاب کنید:\n"]

                for product in products[:20]:
                    lines.append(
                        f"ID: {product['id']} | "
                        f"{product['name']} | "
                        f"{product['price']:,} تومان | "
                        f"موجودی: {product['stock_quantity']}"
                    )

                await update.message.reply_text(
                    "\n".join(lines)
                    + "\n\nشناسه محصول را ارسال کنید:"
                )

            elif flow["step"] == "product":

                try:
                    product_id = int(value)
                except ValueError:
                    await update.message.reply_text(
                        "شناسه محصول باید عدد باشد."
                    )
                    return

                flow["product_id"] = product_id
                flow["step"] = "quantity"

                await update.message.reply_text(
                    "🔢 تعداد محصول را وارد کنید:"
                )

            elif flow["step"] == "quantity":

                try:
                    quantity = int(value)
                except ValueError:
                    await update.message.reply_text(
                        "تعداد باید عدد باشد."
                    )
                    return

                if quantity <= 0:
                    await update.message.reply_text(
                        "تعداد باید بیشتر از صفر باشد."
                    )
                    return

                result = api.create_order({
                    "customer_id": flow["customer_id"],
                    "channel": "telegram",
                    "description": "Order created from Telegram bot",
                    "status": "pending",
                    "products": [
                        {
                            "product_id": flow["product_id"],
                            "quantity": quantity,
                        }
                    ],
                })

                context.user_data.pop("flow", None)

                await update.message.reply_text(
                    "🎉 سفارش با موفقیت ثبت شد!\n\n"
                    f"🧾 شماره سفارش: {result['order_number']}\n"
                    f"👤 مشتری: {result['customer_name']}\n"
                    f"💰 مبلغ: {result['total_amount']:,} تومان\n"
                    f"📌 وضعیت: {result['status_label']}\n\n"
                    "اطلاعات سفارش در ShopPilot ثبت شد.",
                    reply_markup=main_menu()
                )

    except Exception as exc:

        logger.exception("Bot operation failed")

        context.user_data.pop("flow", None)

        await update.message.reply_text(
            f"❌ عملیات ناموفق بود:\n{exc}",
            reply_markup=main_menu()
        )


# --------------------------------------------------
# Cancel
# --------------------------------------------------

async def cancel(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE
):

    if not authorized(update):
        await update.message.reply_text("⛔ دسترسی غیرمجاز.")
        return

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
            filters.TEXT & ~filters.COMMAND,
            text_handler
        )
    )

    logger.info("ShopPilot Telegram Bot started.")

    application.run_polling()


if __name__ == "__main__":
    main()
