"""Events of this module.

Each carries {"request_id": str, "subject_type": str, "subject_id": str}. The module that
asked for the approval listens to them, and applies or closes its own record.
"""

REQUEST_SUBMITTED = "approvals.request.submitted"
REQUEST_APPROVED = "approvals.request.approved"
REQUEST_REJECTED = "approvals.request.rejected"
REQUEST_WITHDRAWN = "approvals.request.withdrawn"
# For one queue that hears all of them.
ANY_REQUEST_EVENT = "approvals.request.*"
