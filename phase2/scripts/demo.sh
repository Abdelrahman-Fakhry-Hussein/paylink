#!/usr/bin/env bash
# Demo for the video: top up, pay a bill, then a failed payment that is refunded.
API=http://localhost:8000
j() { python3 -m json.tool; }
phone="011$(date +%s | tail -c 9)"
SARA=$(curl -s -X POST $API/customers -H 'Content-Type: application/json' -d "{\"name\":\"Sara Ahmed\",\"phone\":\"$phone\"}" | python3 -c "import sys,json;print(json.load(sys.stdin)['id'])")
echo "SARA=$SARA"
curl -s -X POST $API/customers/$SARA/topups -H 'Content-Type: application/json' -d '{"amount":"1000.00","method":"card"}' | j
echo "--- inquiry"
curl -s -X POST $API/inquiries -H 'Content-Type: application/json' -d '{"biller_code":"ELECTROCO","account_number":"12345678"}' | j
echo "--- pay electricity"
curl -s -X POST $API/payments -H 'Content-Type: application/json' -H "Idempotency-Key: demo-1-$phone" -d "{\"payer_id\":\"$SARA\",\"biller_code\":\"ELECTROCO\",\"account_number\":\"12345678\",\"amount\":\"350.00\"}" | j
echo "--- wallet"; curl -s $API/customers/$SARA/wallet | j
sleep 2; echo "--- notifications"; curl -s $API/customers/$SARA/notifications | j
echo "--- FAILED: water bill too high"
curl -s -X POST $API/payments -H 'Content-Type: application/json' -H "Idempotency-Key: demo-2-$phone" -d "{\"payer_id\":\"$SARA\",\"biller_code\":\"AQUACO\",\"account_number\":\"123456\",\"amount\":\"200.00\"}" | j
echo "--- wallet after refund"; curl -s $API/customers/$SARA/wallet | j
sleep 2; curl -s $API/customers/$SARA/notifications | python3 -c "import sys,json;[print(n['channel'],n['status'],n['message']) for n in json.load(sys.stdin)]"
