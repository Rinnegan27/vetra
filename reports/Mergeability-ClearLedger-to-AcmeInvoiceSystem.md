# Mergeability analysis: ClearLedger → acme-invoice-system

**Mergeability KPI: 46/100 (grade D). Run a joint integration program.**

Mergeability is 46/100 (grade D). Run a joint integration program.

| Side | Repository | Commit | Files | Health | AI code risk | Findings |
| --- | --- | --- | --- | --- | --- | --- |
| Source | `github.com/Rinnegan27/ClearLedger` | `92b429042d` | 142 | 72/100 | 18/100 | 64 |
| Target | `github.com/Rinnegan27/acme-invoice-system` | `5355f53774` | 107 | 85/100 | 0/100 | 33 |

Planning estimate: **4.5–7.5 engineer-weeks**.

## Dimensions

| Dimension | Score | Weight | Evidence |
| --- | --- | --- | --- |
| Path conflict safety | 100/100 | 30% | No exact source path collisions across 107 compared paths |
| Shared tech stack | 1/100 | 25% | Shared languages: JavaScript; shared frameworks: none |
| Shared dependencies | 6/100 | 20% | 0 shared dependencies of 40 source and 18 target dependencies |
| Layout alignment | 40/100 | 15% | Shared top-level folders: scripts of 9 source and 5 target folders |
| Combined code quality | 84/100 | 10% | Combined health 78/100 and AI code risk 9/100 |

## Shared

- Languages: JavaScript (2 files in each codebase)
- Frameworks: none
- Dependencies: none
- Top-level folders: scripts
- Path collisions: 0

## Strengths

- No source file path collisions were found, so a mechanical code merge has little direct conflict.
- Shared languages: JavaScript. The combined team can share tooling and review standards where both stacks meet.

## Risks

- No dependency names are shared, so package governance and security scanning stay separate at first.
- No frameworks are shared. The combined platform needs a defined integration boundary.

## Recommendations

- Define one integration boundary and one shared build, lint, and test baseline for the combined stack.
- Create a combined dependency inventory and pin one approved version per shared package.

## Method

- Path conflict safety (30%): exact relative source path collisions.
- Shared tech stack (25%): language mix similarity plus shared frameworks.
- Shared dependencies (20%): overlap of Python and JavaScript package names.
- Layout alignment (15%): overlap of top-level folders.
- Combined code quality (10%): average health and AI code risk from both reports.

## Limitations

- This analysis compares saved repository fingerprints and audit reports. It does not clone, merge, or change either repository.
- Dependency checks compare package names only. Version pins and license terms are not verified.
- A high score means low merge friction. It is not a valuation, legal opinion, or investment advice.
