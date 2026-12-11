from enum import StrEnum


class ErrorCode(StrEnum):
    INTERNAL_ERROR = "internal_error"
    VALIDATION_ERROR = "validation_error"
    UNSUPPORTED_FILE_TYPE = "unsupported_file_type"
    CORRUPT_FILE = "corrupt_file"
    PASSWORD_PROTECTED = "password_protected"  # noqa: S105 - stable public error code
    FILE_TOO_LARGE = "file_too_large"
    PAGE_LIMIT_EXCEEDED = "page_limit_exceeded"
    EMPTY_DOCUMENT = "empty_document"
    NOT_FOUND = "not_found"
    DUPLICATE_INVOICE = "duplicate_invoice"


class DocIntelError(Exception):
    code = ErrorCode.INTERNAL_ERROR
    http_status = 500

    def __init__(self, message: str = "") -> None:
        super().__init__(message)
        self.message = message


class ValidationError(DocIntelError):
    code = ErrorCode.VALIDATION_ERROR
    http_status = 422


class UnsupportedFileType(DocIntelError):
    code = ErrorCode.UNSUPPORTED_FILE_TYPE
    http_status = 415


class CorruptFile(DocIntelError):
    code = ErrorCode.CORRUPT_FILE
    http_status = 422


class PageTooLarge(CorruptFile):
    pass


class PasswordProtected(DocIntelError):
    code = ErrorCode.PASSWORD_PROTECTED
    http_status = 422


class FileTooLarge(DocIntelError):
    code = ErrorCode.FILE_TOO_LARGE
    http_status = 413


class PageLimitExceeded(DocIntelError):
    code = ErrorCode.PAGE_LIMIT_EXCEEDED
    http_status = 413


class EmptyDocument(DocIntelError):
    code = ErrorCode.EMPTY_DOCUMENT
    http_status = 422


class OcrError(DocIntelError):
    pass


class OcrTimeout(OcrError):
    pass


class ResourceNotFound(DocIntelError):
    code = ErrorCode.NOT_FOUND
    http_status = 404


class DuplicateInvoiceError(DocIntelError):
    code = ErrorCode.DUPLICATE_INVOICE
    http_status = 409
