"""The same frozen operating charter for every OMC instruction surface."""
from pathlib import Path


def charter() -> str:
    return Path(__file__).with_name("OPERATING_CHARTER.md").read_text()


def compose(instructions: str) -> str:
    """Keep the doctrine intact before role, mission and source context."""
    return charter() + "\n" + instructions
