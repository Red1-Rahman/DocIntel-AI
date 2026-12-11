# Error code contract

Errors returned by API endpoints use `ErrorResponse` with a stable `code` and a safe, user-facing `message`.

| Code | HTTP status | Meaning |
|---|---:|---|
| `internal_error` | 500 | Unexpected server error |
| `validation_error` | 422 | Submitted or extracted data failed validation |
| `unsupported_file_type` | 415 | File contents are not a supported type |
| `corrupt_file` | 422 | File contents cannot be read |
| `password_protected` | 422 | Document requires a password |
| `file_too_large` | 413 | Upload exceeds the configured byte limit |
| `page_limit_exceeded` | 413 | Document exceeds the configured page limit |
| `empty_document` | 422 | Document contains no pages to process |
| `not_found` | 404 | Requested resource does not exist |
| `duplicate_invoice` | 409 | An invoice with the same normalized supplier and number already exists |
