#!/usr/bin/env bash
# Demo for the video. Press Enter to go to the next step.
API=http://localhost:8000
step() { echo; echo "=== $1"; read -r _; }
field() { python3 -c "import sys,json; d=json.load(sys.stdin); print($1)"; }
post() { curl -s -X POST "$API$1" -H 'Content-Type: application/json' "${@:2}"; }

phone="012$(date +%s | tail -c 9)"
step "1) Register Sara and top up 1000 EGP"
SARA=$(post /customers -d "{\"name\":\"Sara Ahmed\",\"phone\":\"$phone\"}" | field "d['id']")
post /customers/$SARA/topups -d '{"amount":"1000.00","method":"card"}' | field "'wallet available =', d['available']"

step "2) Inquiry: ask ElectroCo for the bill"
post /inquiries -d '{"biller_code":"ELECTROCO","account_number":"12345678"}' | field "'bill =', d['amount'], ' fee =', d['fee'], ' total =', d['total']"

step "3) Pay the electricity bill"
post /payments -H "Idempotency-Key: v-$phone-1" -d "{\"payer_id\":\"$SARA\",\"biller_code\":\"ELECTROCO\",\"account_number\":\"12345678\",\"amount\":\"350.00\"}" | field "'state =', d['state'], '|', d['message']"
curl -s $API/customers/$SARA/wallet | field "'wallet available =', d['available'], ' held =', d['held']"

step "4) Notifications (sent by the worker through Redis)"
sleep 2
curl -s $API/customers/$SARA/notifications | field "'\n'.join(n['channel']+': '+n['status']+' - '+n['message'] for n in d)"

step "5) FAILED payment: water bill is 120.50, we try to pay 200"
post /payments -H "Idempotency-Key: v-$phone-2" -d "{\"payer_id\":\"$SARA\",\"biller_code\":\"AQUACO\",\"account_number\":\"123456\",\"amount\":\"200.00\"}" | field "'state =', d['state'], '\nreason =', d['failure_reason'], '\n', d['message']"
curl -s $API/customers/$SARA/wallet | field "'wallet available =', d['available'], ' held =', d['held'], '(money came back)'"
sleep 2
curl -s $API/customers/$SARA/notifications | field "d[-1]['message']"
echo; echo "=== done"
