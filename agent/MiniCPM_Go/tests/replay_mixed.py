"""Fresh request IDs with the pinned original mixed task driver and grader."""

import os
from pathlib import Path
import sys

if __name__ == "__main__":
    assert sys.flags.isolated and sys.flags.dont_write_bytecode and __debug__
    assert (
        sys.platform == "linux"
        and os.getuid() == 0
        and sys.argv[1:] in (["--paid"], ["--paid", "novel"])
    )
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import novel_terminal

    original = novel_terminal if len(sys.argv) == 3 else novel_terminal.m
    original.PREFIX += {"chat66f": "f", "chat66g": "g"}[Path(__file__).resolve().parent.parent.name]
    del sys.argv[2:]
    sys.argv.extend(["--batch", "A"])
    sys.exit(original.main())
