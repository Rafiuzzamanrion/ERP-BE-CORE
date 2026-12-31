from app.core.exceptions import ConflictError, NotFoundError


class NoWorkflowError(ConflictError):
    code = "NO_APPROVAL_WORKFLOW"
    message = "Nobody has set up who approves this"


class NoApproverError(ConflictError):
    code = "NO_APPROVER"
    message = "Nobody else in the company can approve this"


class ApprovalPendingError(ConflictError):
    code = "APPROVAL_PENDING"
    message = "This is waiting for approval already"


class ApprovalNotFoundError(NotFoundError):
    code = "APPROVAL_NOT_FOUND"
    message = "Approval not found"


class ApprovalClosedError(ConflictError):
    code = "APPROVAL_CLOSED"
    message = "This has been decided already"


class DefaultWorkflowError(ConflictError):
    code = "DEFAULT_WORKFLOW"
    message = "The default workflow stays active and has no conditions"


class DelegationOverlapError(ConflictError):
    code = "DELEGATION_OVERLAP"
    message = "Somebody approves for this person on some of these days already"
