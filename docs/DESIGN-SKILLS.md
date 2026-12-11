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

**History.** The agent files were created during a running Claude Code session, and that session did not register them: starting `ui-ux-architect` and `design-reviewer` failed with "agent type not found". After a session restart all three agents were available. The runs below are from 2026-12-11, after the restart. Each agent made zero tool calls before answering.

**Result: all three skills were preloaded.** Every quote was found verbatim in the installed SKILL.md with `grep`. Each agent also reported that only its own skill's full content was in its context; the other skills appeared only as one-line entries in the list of available skills.

### ui-ux-architect: UI/UX Pro Max

- **Skill in context:** `ui-ux-pro-max` ("UI/UX Pro Max - Design Intelligence"), loaded from `~/.claude/skills/ui-ux-pro-max`.
- **First substantive rule, quoted:** "`color-contrast` - Minimum 4.5:1 ratio for normal text (large text 3:1); Material Design". This is the first bullet of "1. Accessibility (CRITICAL)" in the Quick Reference; verified at SKILL.md line 68.
- **How it will be applied:** Start with the design-system search (`search.py "B2B SaaS support operations dashboard" --design-system -p "Support Copilot"`) with high density, low variance and low motion for a daily-use operations tool. Follow up with single-intent searches for color, typography, UX patterns (focus, validation, live status, confirming money-related actions, loading and empty states), charts (with table alternatives) and the Next.js stack. Check every text and UI color pair against 4.5:1 and 3:1. Order `docs/DESIGN.md` by the skill's rule priorities, leave out mobile-app-only rules, and record which search results were used and any conflicts with the other skills.

### frontend-engineer: Frontend Design

- **Skill in context:** `frontend-design:frontend-design` ("Frontend Design"), loaded from the `frontend-design` 1.1.1 plugin cache. This confirms that `skills:` accepts a plugin-namespaced name.
- **First substantive rule, quoted:** "Approach this as the design lead at a design studio known for giving every client a distinct visual identity that is not mistaken for anyone else's." The first concrete rule that follows: "If the brief does not identify what the product or subject matter is, identify it yourself before designing, and confirm with the client." Both verified in SKILL.md.
- **How it will be applied:** `docs/DESIGN.md` sets the direction, and the skill's own rule is that the brief's words win. Screen-level choices will come from what a support team actually does: triaging the inbox, checking a draft against the policy it cites, and approving money-related replies. The approval moment is where the skill's "spend your boldness in one place" applies. Avoid the template patterns the skill lists, make every border, badge and divider carry information, and follow its writing guidance (sentence case, action-named buttons, errors that say how to recover).
- **Noted conflict:** parts of the skill target marketing pages (for example hero sections). For the dashboard these apply loosely, and conflicts with `docs/DESIGN.md` go to the orchestrator.

### design-reviewer: Impeccable

- **Skill in context:** `impeccable`, loaded from `~/.claude/skills/impeccable`: the full SKILL.md body (core principles, setup, modes, commands table, routing).
- **First substantive rule, quoted:** "Finish the job. No hedging, no shortcuts: the deliverable is complete, except assets the user must provide." (first core principle). Most relevant to this product: "On Operate and Read, ambition shows as precision and restraint, and patterns the visitor already knows earn their place." Both verified in SKILL.md.
- **How it will be applied:** Run the setup launcher (`scripts/impeccable context`) from the project root, falling back to reading the project context directly if it fails. Treat the dashboard as **Operate** mode. Use `critique` with `critique-rubric.md` on every screen, `audit` for accessibility (axe, contrast, keyboard and focus), performance and responsiveness, `adapt` and `harden` for the 375/768/1280/1440 px matrix and edge cases, and `polish` against `craft-floor.md` for the final pass. Judge the rendered app in Playwright, not the source.
- **Not preloaded:** the playbooks under `reference/` are linked from SKILL.md but not part of its body, so the reviewer will read them during the review itself.
