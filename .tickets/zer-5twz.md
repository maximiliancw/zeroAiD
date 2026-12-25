---
id: zer-5twz
status: closed
deps: [zer-7mqh]
links: []
created: 2026-12-25T12:31:40Z
type: feature
priority: 2
assignee: maximiliancw
---
# Analytics hub: local Streamlit app over recorded matches and the advisor log

Plan: docs/superpowers/specs/zeroaid-hub-design.md

## Acceptance Criteria

zeroaid hub opens a local Streamlit app with Dashboard, Insights, Matches (sortable, filterable, searchable), Match detail and Advisor pages from the data in the config folder; zeroaid hub --install registers a login service; all pages render with and without data in AppTest; ruff, ty and pytest pass


## Notes

**2026-12-25T14:20:05Z**

Shipped in 7a7c0e8.
