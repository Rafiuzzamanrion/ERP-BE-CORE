from app.core.exceptions import AppException


class ExportTooLargeError(AppException):
    code = "EXPORT_TOO_LARGE"
    message = "Too many entries for one file. Choose a shorter period."
