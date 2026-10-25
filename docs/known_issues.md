# Known Issues and Defect Log

## Resolved Issues

### ISSUE-001: SQLite Thread Affiliation in Asynchronous Web Frameworks
- **File Reference**: [automation/tessallite_bot/coordinator.py](file:///media/oz/work/my-code/tessallite-automation/tessallite_bot/automation/tessallite_bot/coordinator.py#L98)
- **Description**: SQLite connections instantiated without `check_same_thread=False` raise `sqlite3.ProgrammingError` when queried from FastAPI worker threadpools (`anyio.to_thread.run_sync`).
- **Root Cause**: Python's `sqlite3` module enforces single-thread access by default unless explicitly disabled.
- **Resolution**: Initialized the SQLite database connection with `check_same_thread=False` in `Coordinator._init_state()`.

### ISSUE-002: Remote Machine Agent Probe Path Resolution
- **File Reference**: [automation/tessallite_bot/web/routes_system.py](file:///media/oz/work/my-code/tessallite-automation/tessallite_bot/automation/tessallite_bot/web/routes_system.py#L235)
- **Description**: Machine diagnostic probe used `which <command>` which fails when agent commands are specified as direct absolute or relative paths outside system `$PATH`.
- **Root Cause**: Reliance on `which` rather than testing both shell command availability and direct executable file access.
- **Resolution**: Updated probe command to evaluate `(command -v <target> >/dev/null 2>&1 || test -x <target>)`.

