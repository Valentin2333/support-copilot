# Design skills: discovery and verification

This file records which design skills Support Copilot uses, how each one was found and wired to an agent, and what each agent reported when it was started. It is evidence, so it only states what was actually observed.

## 1. Discovery (2026-12-11)

All three required skills were already installed on the development machine. Nothing was installed or substituted.

| Skill | Registered identifier | Where it comes from | Version | Entry points |
|---|---|---|---|---|
| UI/UX Pro Max | `ui-ux-pro-max` | User skill in `~/.claude/skills/ui-ux-pro-max/` ([repo](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill)) | not stated in SKILL.md | `scripts/search.py "<query>" --design-system -p "<project>"`, plus `--domain` and `--stack` searches. Needs Python 3 (standard library only). |
| Frontend Design | `frontend-design:frontend-design` | Plugin `frontend-design@claude-plugins-official` ([repo](https://github.com/anthropics/skills)) | plugin 1.1.1 | A single skill; guidance is applied while writing UI code. |
| Impeccable | `impeccable` | User skill in `~/.claude/skills/impeccable/` ([repo](https://github.com/pbakaus/impeccable)) | 4.13.8 | `scripts/impeccable context` for setup; playbooks `critique`, `audit`, `adapt`, `harden`, `polish` (and others) in `reference/`. Uses the "Operate" mode for dashboards. |

The identifiers differ from the repository names (for example, Frontend Design is namespaced by its plugin), which is why they were resolved from the installed files rather than guessed.

## 2. Wiring

Each skill is preloaded into exactly one project agent through the `skills:` frontmatter field, which injects the full skill content into the agent's context at startup.

| Agent | File | Preloaded skill |
|---|---|---|
| `ui-ux-architect` | `.claude/agents/ui-ux-architect.md` | `ui-ux-pro-max` |
| `frontend-engineer` | `.claude/agents/frontend-engineer.md` | `frontend-design:frontend-design` |
| `design-reviewer` | `.claude/agents/design-reviewer.md` | `impeccable` |

Each agent file also lists the skill's documented entry points, so the agent knows which scripts and playbooks to run, not just that the skill exists.

The Claude Code docs do not say whether `skills:` accepts plugin-namespaced or user-level names, so this has to be proven by starting each agent (section 3).

## 3. Verification runs

Each agent is started once with no tools allowed and asked to (1) name the skill in its context, (2) quote the skill's first substantive rule verbatim and (3) explain how it will apply the skill to Support Copilot. The quote is then checked against the installed SKILL.md. Without tools, the agent can only quote the skill if it was really preloaded.

**Status: pending.** The agent files were created during a running Claude Code session, and that session did not register them (starting `ui-ux-architect` and `design-reviewer` failed with "agent type not found"). The runs will be repeated after a session restart and recorded here.
