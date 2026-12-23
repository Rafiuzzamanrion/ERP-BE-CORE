from app.core.exceptions import ConflictError, ForbiddenError, NotFoundError


class UserNotFoundError(NotFoundError):
    code = "USER_NOT_FOUND"
    message = "User not found"


class EmailTakenError(ConflictError):
    code = "EMAIL_TAKEN"
    message = "An account with this email already exists"


class PhoneTakenError(ConflictError):
    code = "PHONE_TAKEN"
    message = "An account with this phone number already exists"


class AlreadyMemberError(ConflictError):
    code = "ALREADY_MEMBER"
    message = "This person is already a member"


class MembershipStatusError(ConflictError):
    code = "MEMBERSHIP_STATUS"
    message = "This is not possible in the user's current status"


class UserLimitError(ConflictError):
    code = "USER_LIMIT_REACHED"
    message = "Your plan does not allow more users"


class OwnerProtectedError(ConflictError):
    code = "OWNER_PROTECTED"
    message = "The owner of the company cannot be deactivated or lose the role"


class OwnAccountError(ForbiddenError):
    code = "OWN_ACCOUNT"
    message = "You cannot do this to your own account"
