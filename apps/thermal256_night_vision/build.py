"""Build, verify or privately export thermal256_night_vision from the local backup."""

from pathlib import Path
import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True
    project = Path(__file__).resolve().parent
    if not ({"--verify", "--export-original"} & set(sys.argv[1:])):
        from runpy import run_path

        run_path(str(project.parents[1] / "frameworks" / "PineaSDK" / "build.py"))["main"](
            project.name
        )
        sys.exit(0)
    sys.path.insert(0, str(project.parents[1] / "frameworks" / "PineaSDK" / "tools"))
    from original_projects import main

    main(project.name, project)
