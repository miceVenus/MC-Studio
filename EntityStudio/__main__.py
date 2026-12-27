"""Run from source, optionally sharing a neighboring GameBridge environment."""

import sys
from pathlib import Path

sibling = Path(__file__).resolve().parents[1] / "GameBridge"
if (sibling / "gamebridge/workspace.py").is_file():
    sys.path.insert(0, str(sibling))
    from gamebridge.workspace import launch

    raise SystemExit(launch("entitystudio"))
else:
    from entitystudio.cli import main

    raise SystemExit(main())
