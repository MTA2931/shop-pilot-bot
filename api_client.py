import os

import requests
from urllib.parse import quote

from config import SHOP_API_URL, CUSTOMER_BOT_API_TOKEN

if not CUSTOMER_BOT_API_TOKEN:
    raise RuntimeError("CUSTOMER_BOT_API_TOKEN is missing!")


class ShopPilotAPI:

    def __init__(self):
        self.session = requests.Session()

        self.session.headers.update({
            "Authorization": f"Bearer {CUSTOMER_BOT_API_TOKEN}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        })

    def request(self, method, endpoint, telegram_id, **kwargs):
        headers = kwargs.pop("headers", {})
        headers["X-Telegram-User-ID"] = str(telegram_id)

        try:
            response = self.session.request(
                method,
                f"{SHOP_API_URL}/{endpoint.lstrip('/')}",
                headers=headers,
                timeout=15,
                **kwargs
            )

            if response.status_code == 429:
                raise RuntimeError(
                    "تعداد درخواست‌های API بیش از حد مجاز است. "
                    "لطفاً کمی بعد دوباره تلاش کنید."
                )

            try:
                result = response.json()
            except ValueError as exc:
                raise RuntimeError(
                    f"پاسخ نامعتبر از سرور دریافت شد "
                    f"(HTTP {response.status_code})."
                ) from exc

            if not response.ok or not result.get("success"):
                raise RuntimeError(
                    result.get("message", "درخواست ناموفق بود.")
                )

            return result.get("data") or {}

        except requests.Timeout as exc:
            raise RuntimeError(
                "زمان پاسخ‌گویی سرور به پایان رسید."
            ) from exc

        except requests.ConnectionError as exc:
            raise RuntimeError(
                "ارتباط با سرور ShopPilot برقرار نشد."
            ) from exc

        except requests.RequestException as exc:
            raise RuntimeError(
                "خطا در ارتباط با API."
            ) from exc

    # ------------------------------------------
    # Customer registration / login
    # ------------------------------------------

    def register_customer(self, telegram_id, phone, full_name):
        return self.request(
            "POST",
            "telegram/register",
            telegram_id,
            json={
                "phone": phone,
                "full_name": full_name,
            }
        )

    def get_me(self, telegram_id):
        return self.request(
            "GET",
            "telegram/me",
            telegram_id
        )

    def update_profile(self, telegram_id, full_name=None, address=None):
        payload = {}

        if full_name is not None:
            payload["full_name"] = full_name

        if address is not None:
            payload["address"] = address

        return self.request(
            "PUT",
            "telegram/me",
            telegram_id,
            json=payload,
        )

    # ------------------------------------------
    # Shopping Cart
    # ------------------------------------------

    def get_cart(self, telegram_id):
        return self.request(
            "GET",
            "telegram/cart",
            telegram_id,
        )

    def add_to_cart(self, telegram_id, product_id, quantity=1):
        return self.request(
            "POST",
            "telegram/cart",
            telegram_id,
            json={
                "product_id": product_id,
                "quantity": quantity,
            },
        )

    def update_cart_item(self, telegram_id, product_id, quantity):
        return self.request(
            "PATCH",
            f"telegram/cart/{int(product_id)}",
            telegram_id,
            json={
                "quantity": quantity,
            },
        )

    def remove_cart_item(self, telegram_id, product_id):
        return self.request(
            "DELETE",
            f"telegram/cart/{int(product_id)}",
            telegram_id,
        )

    def clear_cart(self, telegram_id):
        return self.request(
            "DELETE",
            "telegram/cart",
            telegram_id,
        )

    # ------------------------------------------
    # Products
    # ------------------------------------------

    def get_products(self, telegram_id, page=1, per_page=20):
        return self.request(
            "GET",
            "telegram/products",
            telegram_id,
            params={
                "page": page,
                "per_page": per_page,
            }
        )

    def get_product(self, telegram_id, product_id):
        return self.request(
            "GET",
            f"telegram/products/{product_id}",
            telegram_id
        )

    # ------------------------------------------
    # Customer orders
    # ------------------------------------------
    
    def create_order(self, telegram_id, products, description=""):
        return self.request(
            "POST",
            "telegram/orders",
            telegram_id,
            json={
                "channel": "telegram",
                "products": products,
                "description": description,
            }
        )

    def get_my_orders(self, telegram_id, page=1, per_page=6):
        return self.request(
            "GET",
            "telegram/orders",
            telegram_id,
            params={
                "page": page,
                "per_page": per_page,
            }
        )

    def get_order(self, telegram_id, order_number):
        safe_number = quote(str(order_number), safe="")

        return self.request(
            "GET",
            f"telegram/orders/{safe_number}",
            telegram_id
        )

    def get_my_shipments(self, telegram_id, order_number=None):
        params = {}

        if order_number:
            params["order_number"] = str(order_number)

        return self.request(
            "GET",
            "telegram/shipments",
            telegram_id,
            params=params,
        )

    def get_payment_notifications(self):
        return self.request(
            "GET",
            "telegram/payment-notifications",
            0
        )


    def acknowledge_payment_notification(self, order_id):
        return self.request(
            "POST",
            f"telegram/payment-notifications/{int(order_id)}/ack",
            0
        )

    def get_customer_notifications(self):
        return self.request(
            "GET",
            "telegram/customer-notifications",
            0
        )


    def acknowledge_customer_notification(self, account_id):
        return self.request(
            "POST",
            f"telegram/customer-notifications/{int(account_id)}/ack",
            0
        )

    def upload_receipt(self, telegram_id, order_number, image_bytes):
        response = self.session.post(
            f"{SHOP_API_URL}/telegram/orders/{quote(str(order_number), safe='')}/receipt",
            headers={
                "X-Telegram-User-ID": str(telegram_id),
                "Content-Type": None,
            },
            files={
                "receipt": (
                    "receipt.jpg",
                    image_bytes,
                    "image/jpeg"
                )
            },
            timeout=30
        )

        try:
            result = response.json()
        except ValueError:
            raise RuntimeError(
                f"پاسخ نامعتبر سرور: HTTP {response.status_code}"
            )

        if not response.ok or not result.get("success"):
            raise RuntimeError(
                result.get("message", "آپلود رسید انجام نشد.")
            )

        return result.get("data") or {}


    def expire_orders(self):
        return self.request(
            "POST",
            "telegram/expire-orders",
            0
        )

api = ShopPilotAPI()