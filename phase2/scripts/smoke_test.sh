#!/usr/bin/env bash
# End-to-end check against the running docker compose stack (no Python needed, only curl).
# Sara registers, tops up 1000 EGP and pays her 350 EGP electricity bill.
set -euo pipefail
API=${API:-http://localhost:8000}

json() { python3 -c "import sys, json; print(json.load(sys.stdin)$1)"; }

phone="010$(date +%s | tail -c 9)"
sara=$(curl -fsS -X POST "$API/customers" -H 'Content-Type: application/json' \
  -d "{\"name\":\"Sara Ahmed\",\"phone\":\"$phone\"}" | json "['id']")
curl -fsS -X POST "$API/customers/$sara/topups" -H 'Content-Type: application/json' \
  -d '{"amount":"1000.00","method":"card"}' >/dev/null

echo "inquiry: $(curl -fsS -X POST "$API/inquiries" -H 'Content-Type: application/json' \
  -d '{"biller_code":"ELECTROCO","account_number":"12345678"}')"

payment=$(curl -fsS -X POST "$API/payments" -H 'Content-Type: application/json' -H "Idempotency-Key: smoke-$phone" \
  -d "{\"payer_id\":\"$sara\",\"biller_code\":\"ELECTROCO\",\"account_number\":\"12345678\",\"amount\":\"350.00\"}")
state=$(echo "$payment" | json "['state']")
echo "payment state: $state"
echo "wallet: $(curl -fsS "$API/customers/$sara/wallet")"

sleep 2  # notifications are sent by the worker through Redis
echo "notifications: $(curl -fsS "$API/customers/$sara/notifications" | json "[0]['status']")"
[ "$state" = "Completed" ] || { echo "SMOKE TEST FAILED"; exit 1; }
echo "SMOKE TEST PASSED"
