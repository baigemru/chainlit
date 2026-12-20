"""The table. One module per behaviour family; ``SCENARIOS`` is their union."""

from typing import Tuple

from ..spec import Scenario
from .artifacts import ARTIFACTS_SCENARIOS
from .ask import ASK_SCENARIOS
from .bystanders import BYSTANDER_SCENARIOS
from .composer import COMPOSER_SCENARIOS
from .handshake import HANDSHAKE_SCENARIOS
from .orphans import ORPHAN_SCENARIOS, PARENT_SCENARIOS
from .reload import RELOAD_SCENARIOS
from .resume_delete import RESUME_DELETE_SCENARIOS
from .resync import RESYNC_SCENARIOS
from .sidebar import SIDEBAR_SCENARIOS
from .transcript import TRANSCRIPT_SCENARIOS

SCENARIOS: Tuple[Scenario, ...] = (
    ASK_SCENARIOS
    + HANDSHAKE_SCENARIOS
    + BYSTANDER_SCENARIOS
    + TRANSCRIPT_SCENARIOS
    + ORPHAN_SCENARIOS
    + PARENT_SCENARIOS
    + RELOAD_SCENARIOS
    + RESUME_DELETE_SCENARIOS
    + RESYNC_SCENARIOS
    + SIDEBAR_SCENARIOS
    + COMPOSER_SCENARIOS
    + ARTIFACTS_SCENARIOS
)

__all__ = ["SCENARIOS"]
