# Saved audit reports

Each repository has one PDF report and one JSON report (schema `1.2`) in this folder.
All reports come from the Vetra backend, from GitHub HTTPS clones, and are read-only audits.

| Repository | PDF | JSON | Scan ID | Commit |
| --- | --- | --- | --- | --- |
| `Rinnegan27/ClearLedger` | [ClearLedger-Vetra-Report.pdf](ClearLedger-Vetra-Report.pdf) | [ClearLedger-Vetra-Report.json](ClearLedger-Vetra-Report.json) | `8fecff6f-e5af-4b50-ba71-a7f43b95a4de` | `92b429042d` |
| `Rinnegan27/acme-invoice-system` | [AcmeInvoiceSystem-Vetra-Report.pdf](AcmeInvoiceSystem-Vetra-Report.pdf) | [AcmeInvoiceSystem-Vetra-Report.json](AcmeInvoiceSystem-Vetra-Report.json) | `e5214c99-a201-461c-ab37-e16c021fd834` | `5355f53774` |

## Key results

| Metric | ClearLedger | acme-invoice-system |
| --- | --- | --- |
| Files scanned | 142 | 107 |
| Findings | 64 | 33 |
| Code health | 72 / 100 | 85 / 100 |
| AI code risk | 18 / 100 | 0 / 100 |
| Technical debt | 30.8 h | 16.5 h |
| Deal readiness verdict | Remediate before close | Proceed with conditions |
| Deal risk score | 62 / 100 | 32 / 100 |
| Red flags | 5 | 4 |
| PDF pages | 24 | 14 |

## Regenerate a report

1. Sign in to the workspace at `http://127.0.0.1:5173`.
2. Open `http://127.0.0.1:5173/?print=1&scan=<scan_id>` for the selected scan.
3. Use the browser print dialog and select **Save as PDF**.
4. Use **Export JSON** in the Report view to download the raw schema `1.2` report.

The same data is available from the API with a signed-in session:

- `GET /api/scans/{scan_id}` returns the scan record.
- `GET /api/scans/{scan_id}/report` returns the report.

## Scope and limits

- The audits do not run target code, install target dependencies, or change the target repositories.
- The tests check static evidence only. The reports show what was verified and what was not verified.
- The deal-readiness section is a technical screening aid, not financial, legal, or investment advice.
