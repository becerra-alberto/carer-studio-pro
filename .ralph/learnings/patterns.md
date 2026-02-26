# Learnings: patterns

- [Story 6.5] [Timeout postmortem for 6.5] Pre-flight validation pattern needed: Before spawning an agent for a story, verify that all module-level imports in the files the story will touch actually resolve. A simple `python -c \"from pipeline.generate import ...\"` check would have caught this blocker instantly and saved the entire timeout budget.
- [Story 6.5] [Timeout postmortem for 6.5] Pre-flight validation pattern needed: Before spawning an agent for a story, verify that all module-level imports in the files the story will touch actually resolve. A simple `python -c "from pipeline.generate import ..."` check would have caught this blocker instantly and saved the entire timeout budget.
