import requests

from config import SHOP_API_URL, SHOP_API_TOKEN


class ShopPilotAPI:

    def __init__(self):

        self.session = requests.Session()

        self.session.headers.update({
            "Authorization": f"Bearer {SHOP_API_TOKEN}",
            "Content-Type": "application/json",
            "Accept": "application/json"
        })

    def request(self, method, endpoint, **kwargs):

        try:
            response = self.session.request(
                method,
                f"{SHOP_API_URL}/{endpoint.lstrip('/')}",
                timeout=15,
                **kwargs
            )

            response.raise_for_status()

            result = response.json()

            if not result.get("success"):
                raise RuntimeError(
                    result.get("message", "API request failed")
                )

            return result.get("data")

        except requests.RequestException as exc:

            message = "ارتباط با ShopPilot برقرار نشد."

            if exc.response is not None:
                try:
                    message = exc.response.json().get(
                        "message", message
                    )
                except ValueError:
                    pass

            raise RuntimeError(message) from exc

    def get_products(self):
        return self.request("GET", "products")

    def get_customers(self):
        return self.request("GET", "customers")

    def get_orders(self):
        return self.request("GET", "orders")

    def create_customer(self, data):
        return self.request(
            "POST",
            "customers",
            json=data
        )

    def create_order(self, data):
        return self.request(
            "POST",
            "orders",
            json=data
        )

    def update_order_status(self, order_id, status):
        return self.request(
            "PATCH",
            f"orders/{order_id}/status",
            json={"status": status}
        )


api = ShopPilotAPI()