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

All primary keys are UUIDs except the natural composite keys for document pages, document sheets, and invoice line positions. Invoice money uses `NUMERIC(18,4)`. Page text uses a stored English `tsvector` with a GIN index. The partial unique invoice index applies when both normalized supplier and invoice number are present; rows with unknown identifiers remain insertable. Child records cascade with their owning document or invoice.
