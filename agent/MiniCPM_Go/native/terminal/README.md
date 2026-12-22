# Native terminal worker

Build from the MiniCPM Go project root on Linux with the board's C++17 compiler, SQLite, cJSON and OpenSSL development headers.

```sh
g++ -std=c++17 -Os -Wall -Wextra -Wpedantic -fstack-protector-strong \
    -D_FORTIFY_SOURCE=2 -Wl,-z,relro,-z,now -s \
    native/terminal/main.cpp -o go-terminal -lsqlite3 -lcjson -lcrypto
GO_TERMINAL="$PWD/go-terminal" /usr/local/bin/python3 -IB tests/test_terminal_native.py
```

The tests run the specified binary with a temporary database and generated files. They require no board credentials or network. Without `GO_TERMINAL` the tests skip. The legacy Python worker can remain installed for rollback.

## Invocation

Dispatch an approved, already running terminal job under the existing `minicpm-go` account from the service working directory. Invoke `/opt/pineacam/minicpm-go/go-terminal <job_id>` directly as an argv array with the existing minimal environment. The job ID must be a positive decimal integer. The worker opens the existing `go.db` without creating it. It never creates sessions or claims queued or unapproved tasks.

Exit code 0 covers a completed job, a command error reported in the database, or a stale job. Code 64 indicates invalid arguments. Code 70 indicates a worker or database failure. Keep the scheduler's cancellation and reaping logic. Terminal output stays in `jobs.output`. Events carry only a status and job ID. Completion updates the running row and inserts the event in a single transaction.

## Scope and compatibility

The worker uses its own bounded parser and read-only directory descriptors for text pipelines, checks, board metrics and arithmetic. The command never becomes a shell command or executable path. `check` on a Python source uses a fixed isolated system Python compiler process, preferring `/usr/local/bin/python3` and falling back to `/usr/bin/python3`. It receives only length-framed UTF-8 source on stdin and discards the resulting code object. Other commands, including `run` and `calc`, require no Python runtime.

The arithmetic interpreter supports decimal numbers, ASCII variable names, basic numeric functions, assignment, bounded `range` loops, `if`/`else`, `pass`, and literal or numeric `print`. It rejects exact integers outside ±(2⁵³−1), excessive nesting, multiline expressions and unsupported escape sequences. Floating-point formatting, rounding, and some accepted Python spellings differ from CPython. JSON display preserves validated original numeric tokens and escape sequences. Format-check failures identify the file with a short diagnostic. The worker enforces a 35-second overall deadline including SQLite contention and syntax checking.

