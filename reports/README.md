# Saved audit reports

Each repository has one PDF report and one JSON report (schema `1.2`) in this folder.
All reports come from the Vetra backend, from GitHub HTTPS clones, and are read-only audits.

| Repository | PDF | JSON | Scan ID | Commit |
| --- | --- | --- | --- | --- |
| `Rinnegan27/ClearLedger` | [ClearLedger-Vetra-Report.pdf](ClearLedger-Vetra-Report.pdf) | [ClearLedger-Vetra-Report.json](ClearLedger-Vetra-Report.json) | `1274aad9-db5b-49f8-be32-868cb3918a6e` | `92b429042d` |
| `Rinnegan27/acme-invoice-system` | [AcmeInvoiceSystem-Vetra-Report.pdf](AcmeInvoiceSystem-Vetra-Report.pdf) | [AcmeInvoiceSystem-Vetra-Report.json](AcmeInvoiceSystem-Vetra-Report.json) | `9eed6545-cd4e-463b-b3d7-0976f44d2e3d` | `5355f53774` |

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
| PDF pages | 25 | 15 |

## Mergeability analysis

[Mergeability-ClearLedger-to-AcmeInvoiceSystem.md](Mergeability-ClearLedger-to-AcmeInvoiceSystem.md) and [Mergeability-ClearLedger-to-AcmeInvoiceSystem.json](Mergeability-ClearLedger-to-AcmeInvoiceSystem.json) compare the two codebases as source (ClearLedger) and target (acme-invoice-system).

| Mergeability measure | Result |
| --- | --- |
| Mergeability KPI | 46 / 100 (grade D) |
| Verdict | Run a joint integration program |
| Path conflict safety | 100 / 100 (0 colliding paths) |
| Shared tech stack | 1 / 100 (shared language: JavaScript, 2 files in each repo) |
| Shared dependencies | 6 / 100 (0 shared package names of 40 + 18) |
| Layout alignment | 40 / 100 (shared top-level folder: `scripts`) |
| Combined code quality | 84 / 100 |
| Planning estimate | 4.5–7.5 engineer-weeks |

Run the same comparison in the workspace under **Codebase mergeability**, or call `GET /api/scans/mergeability/compare?source=<scan_id>&target=<scan_id>` with a signed-in session.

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
