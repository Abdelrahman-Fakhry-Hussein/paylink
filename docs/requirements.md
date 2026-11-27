# PayLink — Requirements (Phase 1)

Technology (declared, fixed for the project): **Python 3.12 + FastAPI**, PostgreSQL, Docker Compose, GitHub Actions, pytest.

## 1. Problem summary (in our own words)

PayLink is an Egyptian bill-payment company, like Fawry. Customers keep money in a PayLink wallet and use it to pay electricity, water, mobile and internet bills, from the app or at an agent's shop. PayLink earns a small fee on every payment and pays agents a commission.

The hard part is not the screens, it is **money correctness**. PayLink holds customers' money, so it must never charge twice, never charge for a payment the biller did not receive, and never let a balance go negative. Every biller speaks a different "language" (JSON, XML, asynchronous callbacks, daily files) and any of them can be slow, refuse, or not answer. Our backend must handle every one of these failures safely, record every money movement in a ledger, and let the team add a new biller without touching the rest of the system.

## 2. Stakeholders

| Stakeholder | What they want from the system |
|---|---|
| Customer (e.g. Sara) | Pay bills quickly, see the correct balance, never be charged twice, get a clear receipt or reason |
| Agent (shop owner) | Pay on behalf of customers, top up wallets with cash, receive 40% commission |
| Support employee | Find any payment by reference, see its full history, block/unblock accounts, approve refunds |
| Admin | Add/edit/disable billers, change fees and limits without redeploying, see daily totals |
| Billers (ElectroCo, AquaCo, TopUpNet, NetCo) | Receive correct payments with a unique reference; reconcile daily |
| PayLink management | Earn fees, keep customers' trust, extend to new billers cheaply, survive the busiest day |
| Regulator (Central Bank) | Every money movement is auditable: who, when, why |
| Development team | Clear modules, automated tests and pipeline, easy to change |

## 3. User stories with acceptance criteria

Format: *As a … I want … so that …*, then acceptance criteria as **Given / When / Then**. Priority uses MoSCoW (Must / Should / Could).

### Accounts and Wallet

**US-01 Register (FR-1) — Must**
As a customer I want to register with my name and phone so that I get a PayLink wallet.
- Given a phone number that is not registered, When I register, Then an account with verification level **basic** and a wallet with balance 0.00 EGP is created.
- Given a phone number that is already registered, When I register again, Then the request is refused with "Phone is already registered".

**US-02 Upgrade to verified (FR-2) — Should**
As a support employee I want to mark a customer as verified so that their daily limit rises from 5,000 to 30,000 EGP.
- Given a basic customer, When support sets the level to verified, Then the next payment is checked against the 30,000 EGP daily limit, and the change is written to the audit log.

**US-03 View balance (FR-3) — Must**
As a customer I want to see my available and held balance so that I know how much I can spend.
- Given a wallet with 1,000.00 EGP and one pending payment of 352.50 EGP, When I view my wallet, Then I see available 647.50 EGP and held 352.50 EGP.

**US-04 Transaction history (FR-3) — Must**
As a customer I want to see my transaction history so that I can check every movement.
- Given I made a top-up and a payment, When I open my history, Then I see one line per ledger entry with type, amount, date and payment reference, newest first.

**US-05 Top up by card (FR-4) — Must**
As a customer I want to top up my wallet with a (simulated) card so that I can pay bills.
- Given my wallet has 0.00 EGP, When I top up 500.00 EGP by card, Then my available balance is 500.00 EGP and a ledger entry of type topup exists.
- Given an amount of 0 or less, When I top up, Then it is refused.

**US-06 Top up with agent cash (FR-4) — Must**
As an agent I want to top up a customer's wallet with the cash they give me so that customers without cards can use PayLink.
- Given an agent with 1,000.00 EGP float, When the agent tops up 200.00 EGP for a customer, Then the customer gets +200.00 and the agent −200.00.
- Given the agent has only 50.00 EGP, When the agent tries 60.00 EGP, Then it is refused and no balance changes.

**US-07 Balances come from the ledger (FR-5) — Must**
As the finance team we want every balance change to be a ledger entry so that balances can always be recomputed and audited.
- Given any money movement, When it happens, Then ledger entries are written whose amounts add up to zero, and the wallet balance equals the sum of its ledger entries.

### Biller Catalog

**US-08 Manage billers (FR-6) — Must**
As an admin I want to add and edit billers and their services so that customers can pay new companies.
- Given a new biller with code, category, input fields and min/max amount, When the admin saves it, Then it appears in the biller list and the action is audited.

**US-09 Disable a biller (FR-6) — Must**
As an admin I want to disable a biller so that nobody can pay it during an outage or contract problem.
- Given an active biller, When the admin disables it, Then it disappears from the customer list and payments to it are refused with "Biller is disabled".

**US-10 See billers and required fields (FR-7) — Must**
As a customer I want to see the list of billers and which input each one needs so that I enter the right number.
- Given ElectroCo is active, When I open the biller list, Then I see ElectroCo with the field "Meter number (8 digits)".

### Payments

**US-11 Bill inquiry (FR-8) — Must**
As a customer I want to see the bill amount, fee and total before paying so that I know what I will be charged.
- Given ElectroCo says meter 12345678 owes 350.00 EGP, When I run an inquiry, Then I see amount 350.00, fee 2.50, total 352.50 EGP.

**US-12 Pay a bill (FR-9) — Must**
As a customer I want to pay a bill from my wallet so that I do not queue at the office.
- Given I have 1,000.00 EGP and ElectroCo confirms, When I pay 350.00 EGP, Then the payment is Completed, my available balance is 647.50 EGP, and PayLink's fee income grows by 2.50 EGP.

**US-13 Same request twice (FR-10) — Must** *(hard case 1)*
As a customer on a slow network I want a repeated payment request to be ignored so that I am not charged twice.
- Given a payment was made with Idempotency-Key "abc", When the app sends the same request with "abc" again, Then no new payment is created and the first result is returned; the wallet is charged once.

**US-14 Only legal states (FR-11) — Must**
As the business we want every payment to follow only the allowed life cycle so that no payment ends in an impossible state.
- Given a payment in Completed, When any event tries to move it (for example to Refunded), Then the change is refused.
- Given any payment, When it changes state, Then the change is recorded in its history.

**US-15 Hold before calling the biller (FR-12) — Must**
As a customer I want my money reserved before the biller is called and returned if the payment fails so that I never lose money.
- Given a payment of 352.50 EGP, When the biller is called, Then 352.50 EGP has already moved from available to held.
- Given the biller refuses, When the result arrives, Then the held money returns to available and the payment becomes Refunded.

**US-16 Biller too slow (FR-13) — Must** *(hard case 2)*
As a customer I want to be told my payment is being processed when the biller does not answer so that I do not pay again.
- Given ElectroCo takes 12 seconds (timeout 10 s), When I pay, Then the payment becomes Unknown, I see "being processed", and my money stays held.
- Given a payment in Unknown, When 1, 5 and 15 minutes pass, Then PayLink asks the biller again; if still no answer it waits for reconciliation and is **never refunded automatically**.

**US-17 Biller refuses with an error code — Must** *(hard case 3)*
As a customer I want a clear reason when the biller refuses so that I can fix the problem.
- Given AquaCo refuses with code E201, When I pay, Then the payment becomes Failed then Refunded, the hold is released, and I receive an SMS "Amount is more than the water bill".

**US-18 Two payments at the same moment — Must** *(hard case 4)*
As the business we want concurrent payments never to overspend a wallet so that no balance goes negative.
- Given a wallet with 400.00 EGP, When two payments of 352.50 EGP arrive at the same moment, Then exactly one succeeds, the other is Rejected "Insufficient balance", and the balance never goes below zero.

**US-19 Asynchronous callbacks (FR-14) — Must** *(hard case 6)*
As the system we want to accept TopUpNet's callback and ignore duplicates so that a top-up completes once.
- Given TopUpNet answered "accepted", When it calls the callback URL with "success", Then the payment becomes Completed.
- Given the payment is already Completed, When the same callback arrives again, Then it is ignored and written to the log; no money moves.

**US-20 Three different billers (FR-15) — Must**
As management we want ElectroCo (JSON), AquaCo (XML) and TopUpNet (async) supported so that customers can pay electricity, water and mobile.
- Given each biller's mock server, When a customer pays each one, Then each payment completes through its own adapter, and the payment code does not know the protocol.

**US-21 Fees (FR-16) — Must**
As PayLink we want fees calculated by the rules so that every payment is priced correctly.
- Given electricity or water, Then the fee is 2.50 EGP fixed.
- Given a mobile top-up of 100 EGP, Then the fee is 1.50 EGP (1.5%); for 20 EGP it is 1.00 EGP (minimum).
- Given internet 200 EGP, Then 2.00 EGP; 200.01 EGP, Then 4.00 EGP.
- Given a promotion on AquaCo from 1 to 7 December, When paying AquaCo on 3 December, Then the fee is 0; on 8 December it is 2.50.

**US-22 Agent pays for a customer (FR-17) — Should**
As an agent I want to pay a bill at my terminal and earn commission so that my shop makes money.
- Given an agent pays a 350.00 EGP electricity bill (fee 2.50), When it completes, Then the agent wallet is credited 1.00 EGP commission (40% of the fee).

### Fraud checks and limits

**US-23 Limits (FR-18) — Must**
As the business we want payments above the limits rejected with a clear reason so that we follow the rules.
- Given a single payment below 5 EGP or above 10,000 EGP, Then it is Rejected with the limit in the reason.
- Given a basic customer who paid 4,800 EGP today, When paying 300 EGP, Then it is Rejected "Daily limit of 5000 EGP would be exceeded".

**US-24 Velocity rule (FR-19) — Should**
As the business we want to block accounts that pay too fast so that stolen accounts are stopped.
- Given a customer made 5 payments in the last 60 seconds, When they make a 6th, Then it is Rejected and the account is blocked for 10 minutes; after 10 minutes payments work again.

### Support and admin

**US-25 Search a payment (FR-20) — Must**
As a support employee I want to search a payment by reference so that I can answer a customer's call.
- Given reference PL3F9A0C21B7, When I search, Then I see amount, fee, state and the full list of state changes with times and reasons.

**US-26 Block and unblock (FR-21) — Should**
As a support employee I want to block and unblock an account with a reason so that I can stop fraud.
- Given an active account, When I block it with reason "fraud report", Then its payments are Rejected "Account is blocked" until I unblock it; both actions are audited.

**US-27 Notifications (FR-22) — Must**
As a customer I want an SMS and a push message when my payment completes or fails so that I have a receipt.
- Given a payment completes, Then one SMS and one push message containing the reference and the total are created.

**US-28 Notification retry (FR-23) — Should** *(hard case 5)*
As a customer I want PayLink to retry a failed SMS so that I still get my receipt.
- Given the SMS provider is down, When a payment completes, Then the payment is still Completed, the SMS is retried 3 times and then marked undelivered.

**US-29 Change rules without redeploying (FR-24) — Should**
As an admin I want to edit fees and limits at runtime so that business changes do not need a release.
- Given the electricity fee is 2.50, When the admin sets it to 3.00, Then the next inquiry shows 3.00 without restarting the app, and the change is audited.

**US-30 Audit log (FR-25) — Must**
As the regulator I want every money movement and admin action recorded so that I can audit PayLink.
- Given any hold, capture, refund, top-up or admin change, Then an audit record with who, what, when and why exists.

**US-31 Reconciliation (FR-26) — Should** *(hard case 7)*
As the finance team we want a daily comparison with each biller's settlement file so that differences are found.
- Given the settlement file lists a payment PayLink has as Failed, When reconciliation runs, Then that payment is flagged in the report for support to review.
- Given a payment in Unknown is listed in the file, Then it becomes Completed; if it is not listed, Then it becomes Failed and is refunded.

**US-32 Refund a completed payment (FR-27) — Could**
As a customer I want to request a refund of a completed payment so that I get money back for a mistake; support approves it.
- Given a Completed payment, When I request a refund and support approves, Then the money returns to my wallet; if support rejects, nothing changes.

**US-33 Daily totals (FR-28) — Could**
As an admin I want daily totals so that I can follow the business.
- Given today's payments, When I open the report, Then I see number of payments per state, fees earned, commissions paid and failures per biller.

**US-34 Add a new biller (hard case 8) — Must**
As the development team we want to add a biller by adding only its integration and configuration so that growth is cheap.
- Given a new biller "FiberNet", When we add its adapter class and its catalog entry, Then customers can pay it and no other module's code changed.

## 4. Non-functional requirements (measurable)

| ID | Quality | Requirement | How we measure it |
|---|---|---|---|
| NFR-1 | Correctness | 0 double charges and 0 negative balances | Automated tests for hard cases 1 and 4 (duplicate and concurrent payments) must pass in CI on every push |
| NFR-2 | Performance | 100 payments per second sustained for 1 minute against the mock billers, p95 latency ≤ 1 s | Load-test script against docker compose; report the measured rate and p95 |
| NFR-3 | Resilience | An outage of one biller does not stop payments to other billers | Test: AquaCo mock is down, ElectroCo payments still complete |
| NFR-4 | Modifiability | Adding a biller touches only the Biller Integration module and configuration | Hard case 8 test + git diff of the change shows no other module changed |
| NFR-5 | Auditability | 100% of money movements have an audit record with who, when, why | Test that checks every ledger transaction has a matching audit record |
| NFR-6 | Testability | ≥ 70% line coverage on domain logic | Coverage report in CI; the pipeline fails below 70% |
| NFR-7 | Security | Staff endpoints need an API key; callbacks need a shared token; no secrets in the repository | Tests for 401 responses; secrets only through environment variables |
| NFR-8 | Deployability | A new teammate starts the system with `git clone` + `docker compose up` | Checked on a clean machine; CI starts the stack and calls /health |

## 5. Priorities summary

| Priority | User stories |
|---|---|
| Must | US-01, 03–21, 23, 25, 27, 30, 34 |
| Should | US-02, 22, 24, 26, 28, 29, 31 |
| Could | US-32, 33 |

## 6. Questions the AI asked, ambiguities we found, and our decisions

| # | Question / ambiguity | Decision |
|---|---|---|
| 1 | Does the daily limit count the fee, or only the bill amount? | Only the bill amount. The brief says "pay at most 5,000 EGP per day", and the fee is PayLink's charge, not a bill payment. |
| 2 | Which payments count toward the daily limit? | Payments that are not Rejected, Failed or Refunded. Money that came back must not use up the limit. |
| 3 | The velocity rule says "more than 5 in 60 seconds". Is the 6th payment blocked, or the 5th? | The 6th. Five payments are allowed; the 6th is Rejected and starts the 10-minute block. |
| 4 | What does "Failed → Refunded" mean for a payment that was only held? | Releasing the hold back to available. Failed and Refunded happen in one database transaction, so money is never stuck. |
| 5 | Can support refund a payment in Unknown? | No. The brief says Unknown is never refunded automatically. It is decided only by a re-query, callback or reconciliation. |
| 6 | If PayLink cannot even connect to the biller, is the payment Unknown? | No: connection refused means the biller never received it, so it is Failed and refunded. A timeout after the request was sent is Unknown, because the biller might have received it. |
| 7 | How is money stored? | As exact Decimal in code and as integer piasters in the database (352.50 EGP = 35250). Never float. |
| 8 | Who receives the commission, and from where? | The agent's wallet, at completion, taken from the fee: PayLink keeps 60%, the agent gets 40%. |
| 9 | Where do "who" values come from for the audit log? | The user id for customers, the role (admin/support) for staff, and "system" for automatic actions. |
| 10 | Is a full login/OAuth system required? | No. The brief grades the backend. Customer endpoints are open in this project; staff endpoints use an API key. We write this down as a known simplification. |
| 11 | NetCo (batch CSV) is optional. Do we build it? | Not in Phase 2's minimum. The adapter design allows it later, and reconciliation already reads CSV files. |
| 12 | The "refund a failed payment" sequence diagram: refund is automatic or manual? | Automatic: when the biller refuses (or reconciliation proves it never received the payment), the hold is released. A refund of a **completed** payment (FR-27) is the manual one, approved by support. |
