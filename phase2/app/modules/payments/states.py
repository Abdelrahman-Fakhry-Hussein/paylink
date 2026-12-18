"""Payment life cycle (State pattern), exactly the table of section 2.5 of the brief.

Each state is an object that knows which events it accepts and what message the
customer should see. Asking a state for an event it does not allow raises
InvalidTransition, so an illegal move (e.g. Completed -> Refunded) is impossible (FR-11).

    Initiated    --funds_held-------> FundsHeld
    Initiated    --rejected---------> Rejected        (final)
    FundsHeld    --sent_to_biller---> SentToBiller
    SentToBiller --biller_confirmed-> Completed       (final)
    SentToBiller --biller_refused---> Failed
    SentToBiller --timeout----------> Unknown
    Unknown      --biller_confirmed-> Completed
    Unknown      --biller_refused---> Failed
    Failed       --hold_released----> Refunded        (final)
"""

from app.shared.errors import Conflict


class InvalidTransition(Conflict):
    pass


class PaymentState:
    name = ""
    final = False
    transitions: dict[str, str] = {}
    customer_message = ""

    def next_state(self, event: str) -> "PaymentState":
        if event not in self.transitions:
            raise InvalidTransition(f"A payment in state {self.name} cannot handle event '{event}'")
        return STATES[self.transitions[event]]


class Initiated(PaymentState):
    name = "Initiated"
    transitions = {"funds_held": "FundsHeld", "rejected": "Rejected"}
    customer_message = "Payment started."


class FundsHeld(PaymentState):
    name = "FundsHeld"
    transitions = {"sent_to_biller": "SentToBiller"}
    customer_message = "Your money is held for this payment."


class SentToBiller(PaymentState):
    name = "SentToBiller"
    transitions = {"biller_confirmed": "Completed", "biller_refused": "Failed", "timeout": "Unknown"}
    customer_message = "Payment sent to the biller, waiting for confirmation."


class Unknown(PaymentState):
    name = "Unknown"
    # No automatic refund from Unknown: money goes back only when we are sure the biller did not get it.
    transitions = {"biller_confirmed": "Completed", "biller_refused": "Failed"}
    customer_message = "Your payment is being processed. Your money is held safely."


class Completed(PaymentState):
    name = "Completed"
    final = True
    customer_message = "Payment completed."


class Failed(PaymentState):
    name = "Failed"
    transitions = {"hold_released": "Refunded"}
    customer_message = "Payment failed."


class Refunded(PaymentState):
    name = "Refunded"
    final = True
    customer_message = "Payment failed and your money was returned to your wallet."


class Rejected(PaymentState):
    name = "Rejected"
    final = True
    customer_message = "Payment was rejected."


STATES: dict[str, PaymentState] = {
    cls.name: cls() for cls in (Initiated, FundsHeld, SentToBiller, Unknown, Completed, Failed, Refunded, Rejected)
}


def state_of(name: str) -> PaymentState:
    return STATES[name]
