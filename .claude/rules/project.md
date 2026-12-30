# How to use the ECC agents and skills in this repository

The agents, skills and `rules/ecc` files here are a selected copy of
[ECC](https://github.com/affaan-m/ECC) (source commit and licence in `.claude/ECC-LICENSE`).
They are general-purpose. Where one conflicts with this file, `CLAUDE.md`, the existing code
or the user's request, ECC gives way.

## This project comes first

- `Cleverdining---.2` is the production branch, and merging to it deploys. Work on a feature
  branch and merge only when the user says so.
- Do not change UI, styling or animations unless asked, even if a skill or reviewer suggests it.
- Database changes are additive: new columns get a default or allow blank, and nothing is
  dropped or renamed.
- This repository is public. Never commit secrets, and report security findings to the user
  instead of writing them into files, commits or pull requests.
- Never run tests, audits or browser checks that write data against production.
- Backend tests use Django's own runner, not pytest. From `backend_source_code/Restaurants`:
  `USE_SQLITE=1 SECRET_KEY=dev DEBUG=1 python manage.py test <app>`.
- Both frontends use npm. The check is `npm run build` in the app's folder. There is no
  Vitest or Jest, so do not add one just because a skill assumes it.
- Skip ECC steps that need tools this project does not have (ECC helper scripts, Context7, Exa).
  Do not install global or unpinned packages to satisfy them.
- The 80% coverage figure in ECC is a goal for new code, not a reason to widen a change.

## Which one to use

| Work | Use |
|---|---|
| New feature | `orch-add-feature` skill, or the `planner` agent then `tdd-guide` |
| Bug fix | `orch-fix-defect` skill (write the failing test first) |
| Change or clean up existing behaviour | `orch-change-feature`, `orch-refine-code` |
| Django, DRF or Channels code | `django-reviewer` agent, `django-patterns` skill |
| Models, migrations, slow queries | `database-reviewer` agent, `database-migrations` skill |
| Dashboard or guest app code | `react-reviewer` and `typescript-reviewer` agents |
| Login, permissions, payments, webhooks, guest sessions | `security-reviewer` and `silent-failure-hunter` agents |
| A button that does nothing or ends in the wrong state | `click-path-audit` skill |
| Broken build | `react-build-resolver` or `django-build-resolver` agent |
| Risky or cross-app change | `change-impact` skill before starting |
| Before opening a pull request | `verification-loop` skill and the matching reviewer |
| Before a release | `production-audit` skill |

Use the one or two that match the change. Small edits do not need an agent.
