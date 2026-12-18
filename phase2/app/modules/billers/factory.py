"""Factory: biller code -> the right adapter object.

The Payment module only calls create_adapter("AQUACO", timeout); it never imports
a concrete adapter class. Adding a biller = write one adapter class + register it
here + add the biller to config/billers.json (hard case 8).
"""

from app.config import settings
from app.modules.billers.aquaco import AquaCoAdapter
from app.modules.billers.base import BillerAdapter
from app.modules.billers.electroco_v1 import ElectroCoV1Adapter
from app.modules.billers.electroco_v2 import ElectroCoV2Adapter
from app.modules.billers.topupnet import TopUpNetAdapter
from app.shared.errors import BusinessError

_REGISTRY: dict[str, type[BillerAdapter]] = {
    "ELECTROCO": ElectroCoV1Adapter,
    "AQUACO": AquaCoAdapter,
    "TOPUPNET": TopUpNetAdapter,
}


def register_adapter(biller_code: str, adapter_class: type[BillerAdapter]) -> None:
    _REGISTRY[biller_code] = adapter_class


def create_adapter(biller_code: str, timeout: float) -> BillerAdapter:
    if biller_code == "ELECTROCO" and settings.electroco_api_version == "v2":  # change request: ElectroCo v2
        return ElectroCoV2Adapter(settings.billers_base_url, timeout)
    adapter_class = _REGISTRY.get(biller_code)
    if adapter_class is None:
        raise BusinessError(f"No integration exists for biller {biller_code}")
    return adapter_class(settings.billers_base_url, timeout)
