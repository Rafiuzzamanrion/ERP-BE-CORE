from app.core.exceptions import (
    AppException,
    ConflictError,
    FieldsError,
    NotFoundError,
)


def on_field(field: str, message: str) -> list[dict]:
    return [{"field": field, "message": message}]


class AlreadyExistsError(ConflictError):
    code = "ALREADY_EXISTS"
    message = "Another record already has this value"

    def __init__(self, field: str):
        super().__init__(errors=on_field(field, "Already used"))


class InvalidReferenceError(AppException):
    """The record is archived, belongs to somebody else, or does not exist."""

    status_code = 422
    code = "INVALID_REFERENCE"
    message = "Choose a record that is in use"

    def __init__(self, field: str):
        super().__init__(errors=on_field(field, "Choose another one"))


class InUseError(ConflictError):
    """`errors` says what uses the record, and how many times."""

    code = "IN_USE"
    message = "This record is still in use"

    def __init__(self, usage: dict[str, int]):
        super().__init__(
            errors=[{"field": k, "message": str(v)} for k, v in usage.items()]
        )


class DefaultLegalEntityError(ConflictError):
    code = "DEFAULT_LEGAL_ENTITY"
    message = "Make another legal entity the default first"


class DepartmentLoopError(ConflictError):
    code = "DEPARTMENT_LOOP"
    message = "A department cannot be below itself"

    def __init__(self):
        super().__init__(errors=on_field("parent_id", self.message))


class EmployeeNotFoundError(NotFoundError):
    code = "EMPLOYEE_NOT_FOUND"
    message = "Employee not found"


class EmployeeNotDeletableError(ConflictError):
    code = "EMPLOYEE_NOT_DELETABLE"
    message = (
        "Only an employee added by mistake in the last 24 hours, without documents, "
        "can be deleted"
    )


class ReportingLoopError(ConflictError):
    code = "REPORTING_LOOP"
    message = "This manager reports to the employee, directly or through others"

    def __init__(self, field: str):
        super().__init__(errors=on_field(field, self.message))


class InvalidJobDateError(ConflictError):
    code = "INVALID_JOB_DATE"
    message = "The date does not fit the job history"

    def __init__(self, field: str, message: str):
        super().__init__(errors=on_field(field, message))


class JobNotPlannedError(ConflictError):
    code = "JOB_NOT_PLANNED"
    message = "Only a change that has not started can be cancelled"


class CustomFieldError(FieldsError):
    def __init__(self, errors: dict[str, str]):
        super().__init__({f"custom.{key}": text for key, text in errors.items()})


class DocumentNotFoundError(NotFoundError):
    code = "DOCUMENT_NOT_FOUND"
    message = "Document not found"


class DocumentReplacedError(ConflictError):
    code = "DOCUMENT_REPLACED"
    message = "There is a newer version of this document"


class InvalidDocumentError(AppException):
    code = "INVALID_DOCUMENT"
    message = "Use a PDF, JPEG, PNG, WebP or Word (.docx) file"


class DocumentTooLargeError(AppException):
    status_code = 413
    code = "DOCUMENT_TOO_LARGE"
    message = "The file is too large"


class NumberRequiredError(ConflictError):
    code = "NUMBER_REQUIRED"
    message = "This type of document needs a number. Replace the document instead"


class LifecyclePendingError(ConflictError):
    code = "LIFECYCLE_PENDING"
    message = "This employee has the same kind of change waiting already"


class LifecycleClosedError(ConflictError):
    code = "LIFECYCLE_CLOSED"
    message = "Only a change that has not been applied can be cancelled"


class InvalidImportFileError(AppException):
    code = "INVALID_IMPORT_FILE"
    message = "Use the template, saved as .xlsx or .csv"


class ImportFileTooLargeError(AppException):
    status_code = 413
    code = "IMPORT_FILE_TOO_LARGE"
    message = "The file is too large"


class ImportTooManyRowsError(AppException):
    code = "IMPORT_TOO_MANY_ROWS"
    message = "The file has too many rows. Split it into smaller files"


class ImportColumnsError(AppException):
    """`errors` has the headings, as `unknown`, `repeated` or `missing`."""

    status_code = 422
    code = "IMPORT_COLUMNS"
    message = "The headings do not match the template"

    def __init__(self, unknown: list[str], repeated: list[str], missing: list[str]):
        kinds = {"unknown": unknown, "repeated": repeated, "missing": missing}
        super().__init__(
            errors=[
                {"field": kind, "message": name}
                for kind, names in kinds.items()
                for name in names[:20]
            ]
        )


class NothingToImportError(AppException):
    code = "NOTHING_TO_IMPORT"
    message = "The file has no rows that can be imported"


class ImportCheckOldError(ConflictError):
    code = "IMPORT_CHECK_OLD"
    message = "The check is older than 30 minutes. Check the file again"


class ImportClosedError(ConflictError):
    code = "IMPORT_CLOSED"
    message = "This import has started already"


class ImportFileGoneError(ConflictError):
    code = "IMPORT_FILE_GONE"
    message = "The file has been deleted. Upload it again"


class ImportFileChangedError(ConflictError):
    code = "IMPORT_FILE_CHANGED"
    message = "The stored file is not the one that was checked"


class ImportRowsChangedError(ConflictError):
    code = "IMPORT_ROWS_CHANGED"
    message = "Something changed since the check. Check the file again"
