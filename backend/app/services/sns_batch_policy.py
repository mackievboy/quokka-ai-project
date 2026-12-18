"""Choose one Instagram publication shape from the account's live quota."""

from datetime import datetime, timezone


def publication_mode(used: int, total: int, queued: int) -> tuple[str, int]:
    """Return (single|carousel|wait, item count); never treats a queue as consent."""
    if (type(used) is not int or type(total) is not int or type(queued) is not int
            or total <= 0 or used < 0 or used > total or queued < 0):
        raise ValueError('Invalid publishing limit or queue count.')
    if queued == 0 or used == total:
        return 'wait', 0
    if used * 5 < total * 4:
        return 'single', 1
    if queued < 2:
        return 'wait', 0
    return 'carousel', min(queued, 10)


def due_regions(now: datetime, candidates: list[tuple[str, str]]) -> tuple[datetime, list[tuple[str, tuple[str, ...]]]]:
    """Return the five-minute window and ready regional groups of approval IDs."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('A timezone-aware clock is required.')
    tick = now.astimezone(timezone.utc).replace(second=0, microsecond=0)
    tick = tick.replace(minute=tick.minute - tick.minute % 5)
    grouped: dict[str, list[str]] = {}
    seen: set[str] = set()
    for region, approval_id in candidates:
        if not region or not approval_id or approval_id in seen:
            raise ValueError('Invalid or duplicate approval.')
        seen.add(approval_id)
        grouped.setdefault(region, []).append(approval_id)
    groups = [(region, tuple(ids[start:start + 10]))
              for region, ids in sorted(grouped.items())
              for start in range(0, len(ids), 10) if len(ids[start:start + 10]) >= 2]
    return tick, groups
