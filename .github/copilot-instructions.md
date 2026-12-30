# Copilot instructions

## Work through the backlog one task at a time

1. Choose the next ready task in [TASKS.md](../docs/TASKS.md). Read its prerequisites and the relevant acceptance case in [REQUIREMENTS.md](../docs/REQUIREMENTS.md).
2. Record the test oracle before writing tests or implementation.
3. Implement only that task, run the required checks, and record the results. Leave any unverified FreeCAD or printer acceptance gates open.
4. Commit the task separately, without including unrelated worktree changes. Then repeat with the next ready task. If a required prerequisite or check blocks the task, report the blocker rather than marking it complete.

## Write the test oracle first

Before writing or changing implementation code **or its tests**, record a short test oracle for the task. For each case, state the input or setup, the expected result or error, and how to verify it. Include units and tolerances where relevant. Derive expectations from the requirements, a hand calculation, or an independent reference, never from the implementation under test. Mark each check as local, FreeCAD, or printer-dependent.

Use the oracle to write the corresponding tests and implement the task. If you cannot run a required check, preserve the oracle as a reproducible acceptance procedure and report it as unverified. If an expectation changes, document why; do not change it just to make a test pass.
