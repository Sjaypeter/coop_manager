# Copyright (c) 2026, Peter Saint-john and contributors
# For license information, please see license.txt

# import frappe
import frappe
from frappe.model.document import Document
from frappe.utils import getdate, nowdate, flt


class CoopLoanRepayment(Document):

    def validate(self):
        self._validate_loan_is_active()
        self._validate_amount()
        self._validate_date()
        self._snapshot_balance()

    def on_submit(self):
        """Trigger loan balance recalculation after payment is confirmed."""
        self._refresh_loan()

    def on_cancel(self):
        """Reverse: recalculate loan balance after cancellation."""
        self._refresh_loan()

    # private helpers 

    def _validate_loan_is_active(self):
        status = frappe.db.get_value("Coop Loan", self.loan, "status")
        if status != "Active":
            frappe.throw(
                f"Cannot record a repayment against loan {self.loan} "
                f"because its status is <b>{status}</b>. "
                "Repayments can only be posted to Active loans."
            )

    def _validate_amount(self):
        if flt(self.amount_paid) <= 0:
            frappe.throw("Payment amount must be greater than zero.")

        outstanding = frappe.db.get_value("Coop Loan", self.loan, "outstanding_balance")
        if flt(self.amount_paid) > flt(outstanding):
            frappe.throw(
                f"Payment of {frappe.format(self.amount_paid, {'fieldtype': 'Currency'})} "
                f"exceeds the outstanding balance of "
                f"{frappe.format(outstanding, {'fieldtype': 'Currency'})}. "
                "If you are settling the loan fully, enter the exact outstanding amount."
            )

    def _validate_date(self):
        disbursement_date = frappe.db.get_value("Coop Loan", self.loan, "disbursement_date")
        if disbursement_date and getdate(self.payment_date) < getdate(disbursement_date):
            frappe.throw(
                f"Payment date ({self.payment_date}) cannot be before "
                f"the loan disbursement date ({disbursement_date})."
            )
        if getdate(self.payment_date) > getdate(nowdate()):
            frappe.throw("Payment date cannot be in the future.")

    def _snapshot_balance(self):
        """Record the before/after outstanding balance for the audit trail."""
        outstanding = flt(
            frappe.db.get_value("Coop Loan", self.loan, "outstanding_balance") or 0
        )
        self.outstanding_before = outstanding
        self.outstanding_after = max(outstanding - flt(self.amount_paid), 0)

    def _refresh_loan(self):
        """Tell the loan to recompute its balances."""
        loan = frappe.get_doc("Coop Loan", self.loan)
        loan.save(ignore_permissions=True)