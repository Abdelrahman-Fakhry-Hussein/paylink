"""Change request: ElectroCo API v2 (piasters, new field names, signed requests).

The whole hard-case and integration suite can also run against v2:
    TEST_ELECTROCO_VERSION=v2 pytest
"""

from app.config import settings
from app.modules.billers.electroco_v2 import ElectroCoV2Adapter, sign
from app.modules.billers.factory import create_adapter
from tests.conftest import pay, wallet


def test_factory_picks_v2_from_configuration(env):
    settings.electroco_api_version = "v2"
    assert isinstance(create_adapter("ELECTROCO", 10), ElectroCoV2Adapter)


def test_v2_inquiry_converts_piasters_to_pounds(client):
    settings.electroco_api_version = "v2"
    quote = client.post("/inquiries", json={"biller_code": "ELECTROCO", "account_number": "12345678"}).json()
    assert (quote["amount"], quote["fee"], quote["total"]) == ("350.00", "2.50", "352.50")


def test_v2_payment_is_signed_and_completes(client, customer, mock_url):
    settings.electroco_api_version = "v2"
    sara = customer("1000.00")
    payment = pay(client, sara).json()
    assert payment["state"] == "Completed"
    assert payment["biller_reference"].startswith("EC2-")
    assert wallet(client, sara)["available"] == "647.50"


def test_v2_rejects_a_wrong_signature(client, mock_url):
    import httpx

    response = httpx.get(f"{mock_url}/electroco/v2/bills/12345678", headers={"X-Signature": "wrong"})
    assert response.status_code == 401
    good = sign("electroco-dev-secret", "GET", "/electroco/v2/bills/12345678", "")
    assert httpx.get(f"{mock_url}/electroco/v2/bills/12345678", headers={"X-Signature": good}).status_code == 200
