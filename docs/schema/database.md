# Database schema

```mermaid
erDiagram
    DOCUMENTS ||--o{ PAGES : contains
    DOCUMENTS ||--o{ SHEETS : contains
    DOCUMENTS ||--o{ EXTRACTIONS : produces
    DOCUMENTS ||--o{ INVOICES : identifies
    EXTRACTIONS o|--o{ INVOICES : supports
    INVOICES ||--o{ LINE_ITEMS : contains
    INVOICES ||--o{ VALIDATION_ISSUES : has
    INVOICES ||--o{ CORRECTIONS : records
    DOCUMENTS ||--o{ PROCESSING_EVENTS : records
```

All primary keys are UUIDs except the natural composite keys for document pages, document sheets, and invoice line positions. Each uploaded document stores a `storage_key` relative to the configured upload directory, separate from its original filename. Invoice money uses `NUMERIC(18,4)`. Page text uses a stored English `tsvector` with a GIN index. Repository writes derive normalized supplier and invoice-number values from their source identifiers and refresh them when those identifiers change. The partial unique invoice index applies when both normalized values are present; rows with unknown identifiers remain insertable. An invoice's extraction, when present, must belong to the same document. Child records cascade with their owning document or invoice.
