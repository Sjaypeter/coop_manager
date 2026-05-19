# Copyright (c) 2026, Peter Saint-john and contributors
# For license information, please see license.txt

# import frappe
"""
Coop Loan — controller

Loan lifecycle:
  Draft  →  (eligibility check + approval)  →  Approved
  Approved  →  (disbursement)  →  Active
  Active  →  (fully repaid or manually closed)  →  Closed
  Any pre-Active state  →  Cancelled

Eligibility rule (documented assumption):
  A member must satisfy BOTH conditions to receive a loan:
    1. Their total confirmed contributions must be at least 50 % of the
       requested loan amount.
    2. They must have been a member for at least 3 calendar months.

  Rationale: condition 1 ensures the cooperative's lending pool is backed
  by savings; condition 2 discourages opportunistic joining. The 50 %
  threshold is conservative and easy to explain to any member.

  One active loan per member is allowed at a time (enforced on approval).
"""

import frappe
from frappe.model.document import Document
from frappe.utils import nowdate, date_diff, getdate, flt


# Eligibility constants 
MIN_CONTRIBUTION_RATIO = 0.50   # contributions must be >= 50 % of loan amount
MIN_MEMBERSHIP_MONTHS  = 3      # member for at least 3 months


class CoopLoan(Document):

    def validate(self):
        self._validate_member_is_active()
        self._validate_loan_amount()
        self._validate_repayment_period()
        self._compute_monthly_repayment()
        self._refresh_balances()

    def before_submit(self):
        """Eligibility is enforced at submission (= formal application)."""
        self._check_eligibility(raise_on_fail=True)

    def on_submit(self):
        self.status = "Approved"
        self.save(ignore_permissions=True)

    def on_cancel(self):
        self.status = "Cancelled"
        self._update_member_loan_count()

    #  public workflow actions (called by client-side buttons) 

    @frappe.whitelist()
    def disburse(self):
        """Move Approved → Active and record disbursement date."""
        if self.status != "Approved":
            frappe.throw(f"Cannot disburse a loan with status '{self.status}'. Expected 'Approved'.")
        self.status = "Active"
        self.disbursement_date = nowdate()
        self.save(ignore_permissions=True)
        self._update_member_loan_count()
        frappe.msgprint(f"Loan {self.name} disbursed on {self.disbursement_date}.", alert=True)

    @frappe.whitelist()
    def close_loan(self):
        """Manually close a loan (e.g. written off or fully settled offline)."""
        if self.status not in ("Active", "Approved"):
            frappe.throw(f"Cannot close a loan with status '{self.status}'.")
        self.status = "Closed"
        self.save(ignore_permissions=True)
        self._update_member_loan_count()
        frappe.msgprint(f"Loan {self.name} has been closed.", alert=True)

    @frappe.whitelist()
    def check_eligibility(self):
        """Surface eligibility result without blocking — used by the UI button."""
        result = self._check_eligibility(raise_on_fail=False)
        self.eligibility_note = result["message"]
        self.save(ignore_permissions=True)
        return result

    # private helpers 

    def _validate_member_is_active(self):
        status = frappe.db.get_value("Coop Member", self.member, "status")
        if status != "Active":
            frappe.throw(
                f"Member {self.member_name} has status <b>{status}</b>. "
                "Only Active members can apply for loans."
            )

    def _validate_loan_amount(self):
        if flt(self.loan_amount) <= 0:
            frappe.throw("Loan amount must be greater than zero.")

    def _validate_repayment_period(self):
        if int(self.repayment_period_months or 0) <= 0:
            frappe.throw("Repayment period must be at least 1 month.")

    def _compute_monthly_repayment(self):
        """Flat repayment: total ÷ months. No interest (out of scope)."""
        if self.loan_amount and self.repayment_period_months:
            self.monthly_repayment = flt(self.loan_amount) / int(self.repayment_period_months)

    def _refresh_balances(self):
        """Recalculate total_repaid and outstanding_balance from repayment records."""
        total_repaid = frappe.db.get_value(
            "Coop Loan Repayment",
            filters={"loan": self.name, "docstatus": 1},
            fieldname="sum(amount_paid)",
        ) or 0.0

        self.total_repaid = flt(total_repaid)
        self.outstanding_balance = flt(self.loan_amount) - self.total_repaid

        # Auto-close when fully repaid
        if self.outstanding_balance <= 0 and self.status == "Active":
            self.outstanding_balance = 0.0
            self.status = "Closed"
            frappe.msgprint(
                f"Loan {self.name} is fully repaid and has been automatically closed.",
                alert=True,
            )
            self._update_member_loan_count()

    def _check_eligibility(self, raise_on_fail: bool = True) -> dict:
        """
        Apply both eligibility rules and return a structured result.
        If raise_on_fail is True, throws a Frappe error on failure.
        """
        member = frappe.get_doc("Coop Member", self.member)

        # ── Rule 1: minimum contribution balance 
        total_contributions = frappe.db.get_value(
            "Coop Contribution",
            filters={"member": self.member, "docstatus": 1},
            fieldname="sum(amount)",
        ) or 0.0
        required_contributions = flt(self.loan_amount) * MIN_CONTRIBUTION_RATIO
        rule1_pass = flt(total_contributions) >= required_contributions

        # ── Rule 2: minimum membership duration 
        months_as_member = date_diff(nowdate(), member.date_joined) // 30
        rule2_pass = months_as_member >= MIN_MEMBERSHIP_MONTHS

        #  Rule 3: no existing active loan 
        existing_active = frappe.db.count(
            "Coop Loan",
            filters={
                "member": self.member,
                "status": "Active",
                "docstatus": 1,
                "name": ["!=", self.name],
            },
        )
        rule3_pass = existing_active == 0

        passed = rule1_pass and rule2_pass and rule3_pass

        lines = [
            f"Loan Eligibility Assessment for {member.full_name}",
            f"Requested amount: {frappe.format(self.loan_amount, {'fieldtype': 'Currency'})}",
            "",
            f"{'✓' if rule1_pass else '✗'} Contribution balance: "
            f"{frappe.format(total_contributions, {'fieldtype': 'Currency'})} "
            f"(minimum required: {frappe.format(required_contributions, {'fieldtype': 'Currency'})} "
            f"= {int(MIN_CONTRIBUTION_RATIO * 100)}% of loan)",
            "",
            f"{'✓' if rule2_pass else '✗'} Membership duration: "
            f"{months_as_member} month(s) "
            f"(minimum required: {MIN_MEMBERSHIP_MONTHS} months)",
            "",
            f"{'✓' if rule3_pass else '✗'} No existing active loan: "
            f"{'Yes' if rule3_pass else f'{existing_active} active loan(s) found'}",
            "",
            f"Result: {'ELIGIBLE ✓' if passed else 'NOT ELIGIBLE ✗'}",
        ]
        message = "\n".join(lines)

        if not passed and raise_on_fail:
            frappe.throw(message)

        return {"passed": passed, "message": message}

    def _update_member_loan_count(self):
        """Keep the member's active_loan_count in sync."""
        member_doc = frappe.get_doc("Coop Member", self.member)
        member_doc.save(ignore_permissions=True)


#  whitelisted API callable from client scripts 

@frappe.whitelist()
def disburse_loan(loan_name: str):
    loan = frappe.get_doc("Coop Loan", loan_name)
    loan.disburse()


@frappe.whitelist()
def close_loan(loan_name: str):
    loan = frappe.get_doc("Coop Loan", loan_name)
    loan.close_loan()


@frappe.whitelist()
def check_loan_eligibility(loan_name: str):
    loan = frappe.get_doc("Coop Loan", loan_name)
    return loan.check_eligibility()
