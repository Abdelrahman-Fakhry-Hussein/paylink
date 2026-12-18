# Change request: ElectroCo API v2

## What ElectroCo changed (section 2.4 of the brief)

| | v1 | v2 |
|---|---|---|
| Field names | `meter_number`, `reference`, `amount`, `amount_due`, `status: PAID`, `receipt_no` | `meterId`, `paymentRef`, `amountPiasters`, `dueAmountPiasters`, `result: SUCCESS`, `receiptNumber` |
| Amounts | pounds (`350.00`) | piasters (`35000`) |
| Security | none | every request has `X-Signature = HMAC-SHA256(secret, METHOD + "\n" + PATH + "\n" + BODY)` |
| URL | `/electroco/v1/...` | `/electroco/v2/...` |

## How the architecture absorbed it

The rest of PayLink only calls `adapter.inquiry()`, `adapter.pay()`, `adapter.status()` and works
with `Decimal` pounds. So the whole change is **one new Adapter class** plus **three lines in the
Factory**. Which version is used is configuration: `ELECTROCO_API_VERSION=v1|v2`.

## Exactly which files changed

Compared with a copy of the project taken just before the change (`diff -rq`):

| File | Change | Module |
|---|---|---|
| `app/modules/billers/electroco_v2.py` | **new** (adapter: field mapping, pounds ↔ piasters, request signing) | Biller Integration |
| `app/modules/billers/factory.py` | **+3 lines** (import, and choose v2 when configured) | Biller Integration |
| `mock_billers/main.py` | v2 endpoints added to the fake ElectroCo, with signature check | test double, not PayLink |
| `tests/integration/test_electroco_v2.py` | **new** tests | tests |

The diff of `factory.py`:

```diff
 from app.modules.billers.electroco_v1 import ElectroCoV1Adapter
+from app.modules.billers.electroco_v2 import ElectroCoV2Adapter
 from app.modules.billers.topupnet import TopUpNetAdapter
@@
 def create_adapter(biller_code: str, timeout: float) -> BillerAdapter:
+    if biller_code == "ELECTROCO" and settings.electroco_api_version == "v2":  # change request: ElectroCo v2
+        return ElectroCoV2Adapter(settings.billers_base_url, timeout)
     adapter_class = _REGISTRY.get(biller_code)
```

The configuration value `electroco_api_version` and secret `electroco_secret` already existed in
`app/config.py` (read from environment variables), so it did not change for this request.

**No file in `accounts/`, `catalog/`, `payments/`, `fees/`, `fraud/`, `notifications/`,
`reconciliation/`, `admin/` or `shared/` changed.** The ElectroCo `ElectroCoV1Adapter` stays, so
we can roll back by setting `ELECTROCO_API_VERSION=v1`.

## Proof that it works

- `tests/integration/test_electroco_v2.py`: the factory picks v2 from configuration; inquiry turns
  `35000` piasters into `350.00`; a signed payment completes (`EC2-...` receipt); a wrong signature
  gets HTTP 401 from the mock.
- The **whole** test suite (63 tests, including all 8 hard cases) also runs with v2:
  `TEST_ELECTROCO_VERSION=v2 pytest` → 63 passed. CI runs this on every push (`ci.yml`, step
  "Same tests with the ElectroCo v2 adapter").
- To switch the running stack: `ELECTROCO_API_VERSION=v2 docker compose up -d`.

## Reproduce the file list yourself

```bash
git log --oneline -- app/ | head          # find the change-request commit
git diff --stat <commit-before> <commit-after>
```
