# Copyright (c) 2026, Peter Saint-john and contributors
# For license information, please see license.txt

# import frappe
import frappe
from frappe.model.document import Document
from frappe.utils import nowdate, date_diff, getdate


class CoopMember(Document):

    def validate(self):
        """Run all validation checks before saving."""
        self._validate_date_joined()
        self._refresh_computed_fields()

    def before_save(self):
        """Refresh computed summary fields every save."""
        self._refresh_computed_fields()

    def on_update(self):
        """After a status change, cascade effects to open records."""
        if self.has_value_changed("status") and self.status in ("Suspended", "Withdrawn"):
            self._block_pending_loans()

    # private helpers 

    def _validate_date_joined(self):
        if getdate(self.date_joined) > getdate(nowdate()):
            frappe.throw("Date Joined cannot be in the future.")

    def _refresh_computed_fields(self):
        """Recompute total_contributions and active_loan_count from child records."""
        self.total_contributions = frappe.db.get_value(
            "Coop Contribution",
            filters={"member": self.name, "docstatus": 1},
            fieldname="sum(amount)",
        ) or 0.0

        self.active_loan_count = frappe.db.count(
            "Coop Loan",
            filters={"member": self.name, "status": "Active", "docstatus": 1},
        )

    def _block_pending_loans(self):
        """Cancel any Draft loans when a member is suspended or withdrawn."""
        draft_loans = frappe.get_all(
            "Coop Loan",
            filters={"member": self.name, "status": "Draft", "docstatus": 0},
            pluck="name",
        )
        for loan_name in draft_loans:
            loan = frappe.get_doc("Coop Loan", loan_name)
            loan.status = "Cancelled"
            loan.save(ignore_permissions=True)
            frappe.msgprint(
                f"Loan {loan_name} cancelled because member status changed to {self.status}.",
                alert=True,
            )


# whitelisted API methods (callable from client)

@frappe.whitelist()
def get_member_summary(member_name: str) -> dict:
    """
    Returns a quick financial snapshot for a member.
    Called from the Coop Loan form to show eligibility context.
    """
    if not frappe.db.exists("Coop Member", member_name):
        frappe.throw(f"Member {member_name} does not exist.")

    member = frappe.get_doc("Coop Member", member_name)

    total_contributions = frappe.db.get_value(
        "Coop Contribution",
        filters={"member": member_name, "docstatus": 1},
        fieldname="sum(amount)",
    ) or 0.0

    total_loans_outstanding = frappe.db.get_value(
        "Coop Loan",
        filters={"member": member_name, "status": "Active", "docstatus": 1},
        fieldname="sum(outstanding_balance)",
    ) or 0.0

    months_as_member = date_diff(nowdate(), member.date_joined) // 30

    return {
        "full_name": member.full_name,
        "status": member.status,
        "date_joined": str(member.date_joined),
        "months_as_member": months_as_member,
        "total_contributions": total_contributions,
        "total_loans_outstanding": total_loans_outstanding,
        "active_loan_count": member.active_loan_count,
    }