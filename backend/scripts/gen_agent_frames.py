#!/usr/bin/env python
"""Emit the JSON Schema of the Agent Server engine frames from the msgspec structs.

A graph on the Agent Server writes ``{"chainlit": {"t": ...}}`` custom frames
that the engine draws (``chainlit/agent_server/frames.py``). The graph lives
in another repository and builds those frames from generated types; this
schema is what they are generated from, shipped in the wheel beside the
structs, so the source of truth stays here.

Run `python scripts/gen_agent_frames.py` to regenerate, or with `--check` to
fail when the committed file is stale. CI runs the latter, as it does for
`gen_protocol_types.py`.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from chainlit.agent_server.frames import frames_schema

OUTPUT = (
    Path(__file__).resolve().parents[1]
    / "chainlit"
    / "agent_server"
    / "frames.schema.json"
)


def render() -> str:
    schema = {
        "$comment": (
            "Generated from backend/chainlit/agent_server/frames.py by "
            "scripts/gen_agent_frames.py. Do not edit."
        ),
        **frames_schema(),
    }
    return json.dumps(schema, indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check",
        action="store_true",
        help="exit non-zero when the committed file is out of date",
    )
    args = parser.parse_args()
    generated = render()
    if args.check:
        current = OUTPUT.read_text() if OUTPUT.exists() else ""
        if current != generated:
            print(
                f"{OUTPUT.name} is out of date. Run `python scripts/gen_agent_frames.py` "
                "in backend/ and commit the result.",
                file=sys.stderr,
            )
            return 1
        print(f"{OUTPUT.name} is up to date")
        return 0
    OUTPUT.write_text(generated)
    print(f"wrote {OUTPUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
