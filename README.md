# Support Copilot

An AI support copilot for a small online store. A customer email arrives, a LangGraph agent classifies it, looks up the order, searches store policies and drafts a reply that cites the policy it used. Anything involving money waits for human approval in a dashboard, and every LLM call is logged with tokens, cost and latency.

Work in progress: built in nine milestones, one pull request each. Setup and architecture docs land with the release milestone; the stack is described in [docs/adr/0001-stack-choices.md](docs/adr/0001-stack-choices.md).
