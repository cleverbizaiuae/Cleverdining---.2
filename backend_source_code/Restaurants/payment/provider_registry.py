from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional

from django.utils import timezone
from rest_framework.exceptions import ValidationError


@dataclass(frozen=True)
class CredentialField:
    key: str
    label: str
    secret: bool = True
    required: bool = True
    placeholder: str = ""


@dataclass(frozen=True)
class ProviderMetadata:
    code: str
    name: str
    logo_url: str
    description: str
    documentation_url: str
    supported_countries: List[str]
    supported_currencies: List[str]
    supported_payment_methods: List[str]
    status_label: str = "recommended"
    credentials: List[CredentialField] = field(default_factory=list)


PAYMENT_PROVIDER_CODES = ["stripe", "checkout", "payme", "paystack", "adyen", "worldpay", "sumup", "square"]


def provider_choices(include_legacy: bool = True):
    choices = [
        ("stripe", "Stripe"),
        ("checkout", "Checkout.com"),
        ("payme", "PayMe"),
        ("paystack", "Paystack"),
        ("adyen", "Adyen"),
        ("worldpay", "Worldpay"),
        ("sumup", "SumUp"),
        ("square", "Square"),
    ]
    if include_legacy:
        # PayTabs remains supported for existing UAE restaurants.
        choices.insert(2, ("paytabs", "PayTabs"))
    return choices

PROVIDER_METADATA: Dict[str, ProviderMetadata] = {
    "stripe": ProviderMetadata(
        code="stripe",
        name="Stripe",
        logo_url="https://stripe.com/favicon.ico",
        description="Card, wallet, and hosted checkout payments.",
        documentation_url="https://docs.stripe.com/payments/checkout",
        supported_countries=["UAE", "UK", "US", "EU"],
        supported_currencies=["AED", "GBP", "USD", "EUR"],
        supported_payment_methods=["card", "apple_pay", "google_pay"],
        status_label="recommended",
        credentials=[
            CredentialField("publishable_key", "Publishable Key", secret=False, placeholder="pk_live_..."),
            CredentialField("secret_key", "Secret Key", secret=True, placeholder="sk_live_..."),
            CredentialField("webhook_secret", "Webhook Secret", secret=True, required=False, placeholder="whsec_..."),
        ],
    ),
    "checkout": ProviderMetadata(
        code="checkout",
        name="Checkout.com",
        logo_url="",
        description="Hosted Payments Page for card and wallet payments.",
        documentation_url="https://www.checkout.com/docs/payments/accept-payments/accept-a-payment-on-a-hosted-page",
        supported_countries=["UAE", "UK", "US", "EU"],
        supported_currencies=["AED", "GBP", "USD", "EUR"],
        supported_payment_methods=["card", "apple_pay", "google_pay"],
        status_label="recommended",
        credentials=[
            CredentialField("public_key", "Public Key", secret=False, placeholder="pk_..."),
            CredentialField("secret_key", "Secret Key", secret=True, placeholder="sk_..."),
            CredentialField("webhook_secret", "Webhook Secret", secret=True, required=False),
        ],
    ),
    "payme": ProviderMetadata(
        code="payme",
        name="PayMe",
        logo_url="",
        description="Open banking provider for UK bank payments.",
        documentation_url="https://www.payme.com/",
        supported_countries=["UK"],
        supported_currencies=["GBP"],
        supported_payment_methods=["open_banking", "bank_transfer"],
        status_label="beta",
        credentials=[
            CredentialField("merchant_id", "Merchant ID", secret=False),
            CredentialField("api_key", "API Key", secret=True),
            CredentialField("secret", "Secret", secret=True, required=False),
            CredentialField("webhook_url", "Webhook URL", secret=False, required=False),
        ],
    ),
    "paystack": ProviderMetadata(
        code="paystack",
        name="Paystack",
        logo_url="",
        description="Ghana mobile money (MTN MoMo, Telecel Cash, AirtelTigo Money) and cards via Paystack Checkout.",
        documentation_url="https://paystack.com/docs/v2/gh/payments/channels/mobile-money",
        supported_countries=["GH"],
        supported_currencies=["GHS"],
        supported_payment_methods=["mobile_money", "card"],
        status_label="recommended",
        credentials=[
            CredentialField("public_key", "Public Key", secret=False, required=False, placeholder="pk_live_..."),
            CredentialField("secret_key", "Secret Key", secret=True, placeholder="sk_live_..."),
        ],
    ),
    "adyen": ProviderMetadata(
        code="adyen",
        name="Adyen",
        logo_url="",
        description="Enterprise acquiring, cards, wallets, and local payment methods.",
        documentation_url="https://docs.adyen.com/online-payments/",
        supported_countries=["UAE", "UK", "US", "EU"],
        supported_currencies=["AED", "GBP", "USD", "EUR"],
        supported_payment_methods=["card", "apple_pay", "google_pay", "local_methods"],
        status_label="beta",
        credentials=[
            CredentialField("merchant_account", "Merchant Account", secret=False),
            CredentialField("api_key", "API Key", secret=True),
            CredentialField("client_key", "Client Key", secret=False),
            CredentialField("hmac_key", "HMAC Key", secret=True, required=False),
            CredentialField("webhook_username", "Webhook Username", secret=True, required=False),
            CredentialField("webhook_password", "Webhook Password", secret=True, required=False),
        ],
    ),
    "worldpay": ProviderMetadata(
        code="worldpay",
        name="Worldpay",
        logo_url="",
        description="Card acquiring and hosted payment integrations.",
        documentation_url="https://developer.worldpay.com/",
        supported_countries=["UK", "US", "EU"],
        supported_currencies=["GBP", "USD", "EUR"],
        supported_payment_methods=["card", "wallets"],
        status_label="beta",
        credentials=[
            CredentialField("merchant_code", "Merchant Code", secret=False),
            CredentialField("service_key", "Service Key", secret=True),
            CredentialField("username", "Username", secret=False),
            CredentialField("password", "Password", secret=True),
            CredentialField("webhook_secret", "Webhook Secret", secret=True, required=False),
        ],
    ),
    "sumup": ProviderMetadata(
        code="sumup",
        name="SumUp",
        logo_url="",
        description="Simple merchant checkout payments. Deferred until business demand justifies support.",
        documentation_url="https://developer.sumup.com/",
        supported_countries=["UK", "EU", "US"],
        supported_currencies=["GBP", "EUR", "USD"],
        supported_payment_methods=["card", "payment_link"],
        status_label="coming_soon",
        credentials=[
            CredentialField("api_key", "API Key", secret=True),
            CredentialField("merchant_code", "Merchant Code", secret=False),
            CredentialField("client_id", "OAuth Client ID", secret=False, required=False),
            CredentialField("client_secret", "OAuth Client Secret", secret=True, required=False),
        ],
    ),
    "square": ProviderMetadata(
        code="square",
        name="Square",
        logo_url="",
        description="Square online payments for supported markets only.",
        documentation_url="https://developer.squareup.com/docs/payments-api/overview",
        supported_countries=["US", "UK", "Canada", "Australia", "Japan", "Ireland", "France", "Spain"],
        supported_currencies=["GBP", "USD", "EUR"],
        supported_payment_methods=["card", "apple_pay", "google_pay", "cash_app_pay"],
        status_label="beta",
        credentials=[
            CredentialField("access_token", "Access Token", secret=True),
            CredentialField("application_id", "Application ID", secret=False),
            CredentialField("location_id", "Location ID", secret=False),
            CredentialField("webhook_signature_key", "Webhook Signature Key", secret=True, required=False),
        ],
    ),
}


def get_provider_metadata(provider: str) -> ProviderMetadata:
    code = (provider or "").strip().lower()
    if code not in PROVIDER_METADATA:
        raise ValidationError(f"Unsupported payment provider: {provider}")
    return PROVIDER_METADATA[code]


def provider_metadata_payload(provider: str) -> Dict[str, Any]:
    meta = get_provider_metadata(provider)
    return {
        "code": meta.code,
        "name": meta.name,
        "logoUrl": meta.logo_url,
        "description": meta.description,
        "documentationUrl": meta.documentation_url,
        "supportedCountries": meta.supported_countries,
        "supportedCurrencies": meta.supported_currencies,
        "supportedPaymentMethods": meta.supported_payment_methods,
        "statusLabel": meta.status_label,
        "credentialFields": [field.__dict__ for field in meta.credentials],
    }


class PaymentProvider:
    code = "base"

    def __init__(self, gateway=None):
        self.gateway = gateway
        self.meta = get_provider_metadata(self.code)

    def initialize(self):
        return True

    def validate_credentials(self, credentials: Optional[Dict[str, Any]] = None):
        credentials = credentials or (self.gateway.get_credentials() if self.gateway else {})
        missing = [field.label for field in self.meta.credentials if field.required and not credentials.get(field.key)]
        if missing:
            raise ValidationError(f"Missing required credentials: {', '.join(missing)}")
        return {"ok": True, "provider": self.code, "validatedAt": timezone.now().isoformat()}

    def create_payment(self, *args, **kwargs):
        raise ValidationError(f"{self.meta.name} payment execution is not enabled for hosted checkout yet.")

    def capture_payment(self, *args, **kwargs):
        raise ValidationError(f"{self.meta.name} capture is not configured.")

    def refund_payment(self, *args, **kwargs):
        raise ValidationError(f"{self.meta.name} refunds are not configured.")

    def webhook(self, request):
        return {"status": "ignored", "provider": self.code}

    def health_check(self):
        self.validate_credentials()
        return {"ok": True, "provider": self.code, "checkedAt": timezone.now().isoformat()}


class StripeProvider(PaymentProvider):
    code = "stripe"

    def health_check(self):
        credentials = self.gateway.get_credentials() if self.gateway else {}
        self.validate_credentials(credentials)
        try:
            import stripe

            stripe.api_key = credentials.get("secret_key")
            account = stripe.Account.retrieve()
            return {
                "ok": True,
                "provider": self.code,
                "accountId": account.get("id"),
                "chargesEnabled": bool(account.get("charges_enabled")),
                "payoutsEnabled": bool(account.get("payouts_enabled")),
                "checkedAt": timezone.now().isoformat(),
            }
        except Exception as exc:
            raise ValidationError(f"Stripe health check failed: {str(exc)}")


class CheckoutProvider(PaymentProvider):
    code = "checkout"

    def health_check(self):
        credentials = self.gateway.get_credentials() if self.gateway else {}
        self.validate_credentials(credentials)
        secret_key = credentials.get("secret_key")
        sandbox = getattr(self.gateway, "sandbox_mode", True)
        api_base = "https://api.sandbox.checkout.com" if sandbox else "https://api.checkout.com"
        headers = {"Authorization": f"Bearer {secret_key}", "Content-Type": "application/json"}

        try:
            import requests

            # Processing channels are merchant-scoped and validate that the key can
            # reach Checkout.com APIs. Some accounts may not expose this endpoint,
            # so use workflows as a conservative fallback before failing.
            checked_url = None
            for path in ("/processing-channels", "/workflows"):
                checked_url = f"{api_base}{path}"
                response = requests.get(checked_url, headers=headers, timeout=12)
                if response.status_code in (200, 201):
                    return {
                        "ok": True,
                        "provider": self.code,
                        "endpoint": path,
                        "checkedAt": timezone.now().isoformat(),
                    }
                if response.status_code in (401, 403):
                    break
            raise ValidationError(f"Checkout.com health check failed with HTTP {response.status_code} at {checked_url}")
        except ValidationError:
            raise
        except Exception as exc:
            raise ValidationError(f"Checkout.com health check failed: {str(exc)}")


class PayMeProvider(PaymentProvider):
    code = "payme"


class PaystackProvider(PaymentProvider):
    code = "paystack"

    def health_check(self):
        credentials = self.gateway.get_credentials() if self.gateway else {}
        self.validate_credentials(credentials)
        try:
            import requests

            response = requests.get(
                "https://api.paystack.co/balance",
                headers={"Authorization": f"Bearer {credentials.get('secret_key')}"},
                timeout=12,
            )
            payload = response.json()
        except Exception as exc:
            raise ValidationError(f"Paystack health check failed: {str(exc)}")
        if response.status_code != 200 or not payload.get("status"):
            raise ValidationError(
                f"Paystack health check failed: {payload.get('message') or f'HTTP {response.status_code}'}"
            )
        return {
            "ok": True,
            "provider": self.code,
            "liveMode": str(credentials.get("secret_key", "")).startswith("sk_live_"),
            "checkedAt": timezone.now().isoformat(),
        }


class AdyenProvider(PaymentProvider):
    code = "adyen"


class WorldpayProvider(PaymentProvider):
    code = "worldpay"


class SumUpProvider(PaymentProvider):
    code = "sumup"


class SquareProvider(PaymentProvider):
    code = "square"


PROVIDER_CLASSES = {
    "stripe": StripeProvider,
    "checkout": CheckoutProvider,
    "payme": PayMeProvider,
    "paystack": PaystackProvider,
    "adyen": AdyenProvider,
    "worldpay": WorldpayProvider,
    "sumup": SumUpProvider,
    "square": SquareProvider,
}


def get_provider(provider: str, gateway=None) -> PaymentProvider:
    code = (provider or "").strip().lower()
    cls = PROVIDER_CLASSES.get(code)
    if not cls:
        raise ValidationError(f"Unsupported payment provider: {provider}")
    return cls(gateway)
