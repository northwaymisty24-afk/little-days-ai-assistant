# Documentation Index

Read these documents in order:

| Order | Document | What it answers |
|---|---|---|
| 1 | [PRD](PRD_v0.7.docx) | What the product must do and which product rules cannot be broken |
| 2 | [MVP technical specification](MVP_SPEC_v1.0.docx) | How the MVP is divided, implemented, connected, and accepted |
| 3 | [SPEC reading guide](spec-reading-guide.md) | A one-page orientation to the target architecture versus the current MVP |
| 4 | [WeChat integration notes](wechat-integration.md) | Local mock behavior, real-account prerequisites, and platform risks |
| 5 | [Acceptance cases and data-state baseline](acceptance-cases.md) | What each case must write to `raw_events` and `tasks`, and which cases pass or remain skipped |
| 6 | [Lead confirmation checklist](open-questions.md) | Plain-language data model, decisions that need confirmation, and their data-state impact |
| 7 | [CI/CD guide](ci-cd.md) | Pull-request checks, release builds, and deployment boundaries |
| 8 | [Member-one channel runbook](member-one-channel.md) | H5 session wiring, WeChat identity, delivery evidence and deployment |

The PRD is the product source. The technical specification is the engineering baseline. When they conflict, visible product behavior follows the PRD, technical structure follows the specification, and the conflict must be recorded rather than resolved silently.

## Current iteration proposals

- [Role ②–③ interface proposal](role-two-three-interface-proposal.md): review draft based on PR #4 and PR #5, covering completion dates, task hierarchy, diary provenance, shared evidence, and migration ownership. This is not an implemented or approved contract; accepted definitions must move to `contracts/` before implementation.
- [Role ③ local services](role-three-services.md): diary, plans, reviews, experiences, annotation CLI, migration and integration limitations.
- [Role ③ annotation fields](role-three-fields.md): strict validation, review history, CSV import and export denominators.
- [Role ③ delivery checklist](role-three-handoff.md): completed work, unresolved dependencies, test evidence, and rollback requirements.

## Repository documentation rules

- Keep product requirements, engineering contracts, runbooks, and acceptance records here.
- Do not add personal study notes, agent working transcripts, group-chat drafts, login screenshots, or unrelated experiments.
- Put environment-specific host names, account identifiers, and credentials in local configuration or repository secrets.

## 2026-12-22 独立仓库交付

- [交付索引与迁仓核查](repository-handover.md)
- [公网真实验收报告](production-acceptance-20261222.md)
- [当前交付状态](delivery-status.md)
- [真实模型评测](evaluation/20261222-live/README.md)
- [手机验收操作](mobile-acceptance.md)
- [Linux 部署](urgent-deployment-linux.md)
