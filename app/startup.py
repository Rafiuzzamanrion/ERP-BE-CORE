"""What modules tell each other before anything runs.

Called by the API, the worker, the consumer and the seeds. Safe to call again.
"""

from app.modules.hrm_core.approvals import register as register_hrm


def register_modules() -> None:
    register_hrm()
