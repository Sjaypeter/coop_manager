# Copyright (c) 2026, Peter Saint-john and contributors
# For license information, please see license.txt

# import frappe
import frappe
from frappe.model.document import Document
from frappe.utils import getdate, nowdate


class CoopContribution(Document):

    def validate(self):
        self._validate_member_is_active()
        self._validate_amount()
        self._validate_date()

    def on_submit(self):
        """Refresh the member's running total after submission."""
        self._update_member_totals()

    def on_cancel(self):
        """Reverse the member's running total on cancellation."""
        self._update_member_totals()

    # private helpers 

    def _validate_member_is_active(self):
        status = frappe.db.get_value("Coop Member", self.member, "status")
        if status != "Active":
            frappe.throw(
                f"Cannot record a contribution for member {self.member_name} "
                f"because their status is <b>{status}</b>. "
                "Only Active members can make contributions."
            )

    def _validate_amount(self):
        if self.amount <= 0:
            frappe.throw("Contribution amount must be greater than zero.")

    def _validate_date(self):
        member_joined = frappe.db.get_value("Coop Member", self.member, "date_joined")
        if getdate(self.contribution_date) < getdate(member_joined):
            frappe.throw(
                f"Contribution date ({self.contribution_date}) cannot be before "
                f"the member's join date ({member_joined})."
            )
        if getdate(self.contribution_date) > getdate(nowdate()):
            frappe.throw("Contribution date cannot be in the future.")

    def _update_member_totals(self):
        """Tell the member doc to recompute its summary fields."""
        member_doc = frappe.get_doc("Coop Member", self.member)
        member_doc.save(ignore_permissions=True)s
