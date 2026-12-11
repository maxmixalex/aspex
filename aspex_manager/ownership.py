"""Retain existing operation owners until their actual USB child exit is observed."""

from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass

from finalizer.windows_output import UnconfirmedWorkerExitError


@dataclass
class RetainedDeployment:
    error: UnconfirmedWorkerExitError
    stack: ExitStack
    resources: tuple[object, ...]
    release_failed: bool = False


_RETAINED_DEPLOYMENTS: list[RetainedDeployment] = []


def retain_owners(
    error: UnconfirmedWorkerExitError, owners: ExitStack, resources: tuple[object, ...]
) -> None:
    """Keep the existing operation's resources on its still-running owner thread."""
    _RETAINED_DEPLOYMENTS.append(RetainedDeployment(error, owners.pop_all(), resources))


def confirm_retained_exit(error: UnconfirmedWorkerExitError) -> bool:
    """Called by the still-running operation thread; never retries device I/O."""
    retained = next((item for item in _RETAINED_DEPLOYMENTS if item.error is error), None)
    if retained is None:
        raise OSError("The failed deployment owner is not retained")
    if retained.release_failed:
        raise OSError("Deployment cleanup previously failed; restart Manager after confirmed exit")
    if not error.owner.confirm_exit():
        return False
    try:
        retained.stack.close()
    except BaseException:
        # Keep the resource objects alive even after ExitStack has popped its
        # callbacks. An uncertain native CloseHandle must never be repeated.
        retained.release_failed = True
        raise
    _RETAINED_DEPLOYMENTS.remove(retained)
    return True
