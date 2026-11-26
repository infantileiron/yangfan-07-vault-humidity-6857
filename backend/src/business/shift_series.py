"""Point-in-time shift readings.

Humidity for a room/shift endpoint may arrive a shift late or be corrected
afterwards. Every imported row therefore keeps both the reading time
(``shift_at``) and the time at which the workbench actually received it
(``received_at``), plus the original reading when a correction is imported.

The series is rebuilt per *issue time*: an observation is only visible when its
``received_at`` is not later than the issue time. No forward-fill is ever used;
a room/shift whose features have not arrived by issue time is skipped.
"""

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from math import cos, pi, sin

SHIFT = timedelta(hours=8)
# A reading counts as "on time" while it arrives within the same shift.
ON_TIME_GRACE = timedelta(minutes=30)
TIME_FORMAT = "%Y-%m-%d %H:%M"


def parse_stamp(value, label):
    if value in (None, ""):
        return None
    try:
        stamp = datetime.strptime(value, TIME_FORMAT)
    except (ValueError, TypeError) as exc:
        raise ValueError(f"{label} 应使用 YYYY-MM-DD HH:MM 格式。") from exc
    if stamp.strftime(TIME_FORMAT) != value:
        raise ValueError(f"{label} 应使用 YYYY-MM-DD HH:MM 格式。")
    return stamp


@dataclass(frozen=True)
class ReadingVersion:
    """One imported statement about a (room, shift endpoint)."""

    sample_id: str
    room: str
    at: datetime
    inside_rh: float
    outside_rh: float
    door_minutes: float
    received_at: datetime
    original_inside_rh: float | None = None

    @property
    def corrected(self) -> bool:
        return (
            self.original_inside_rh is not None
            and self.original_inside_rh != self.inside_rh
        )


@dataclass(frozen=True)
class Reading:
    """The visible statement about an endpoint at some issue time."""

    sample_id: str
    room: str
    at: datetime
    inside_rh: float
    outside_rh: float
    door_minutes: float
    received_at: datetime
    original_inside_rh: float | None = None

    @property
    def corrected(self) -> bool:
        return (
            self.original_inside_rh is not None
            and self.original_inside_rh != self.inside_rh
        )


@dataclass(frozen=True)
class ShiftInputs:
    current: Reading
    previous: Reading

    @property
    def target_at(self) -> datetime:
        return self.current.at + SHIFT

    @property
    def features(self) -> tuple[float, ...]:
        phase = self.target_at.hour / 24 * 2 * pi
        return (
            self.current.inside_rh,
            self.current.inside_rh - self.previous.inside_rh,
            self.current.outside_rh,
            self.current.door_minutes,
            sin(phase),
            cos(phase),
        )


@dataclass(frozen=True)
class Example:
    """A scored room/shift.

    ``actual_rh`` is the target version visible eight hours after the target
    handoff (at the next endpoint), which is the version both forecasts are
    scored against.
    """

    inputs: ShiftInputs
    actual_rh: float
    target_received_at: datetime
    target_corrected: bool = False


@dataclass
class RoomSeries:
    room: str
    # endpoint datetime -> every imported version, earliest received first
    versions: dict[datetime, list[ReadingVersion]] = field(default_factory=dict)

    def visible(self, at: datetime, endpoint: datetime) -> Reading | None:
        """Latest version of ``endpoint`` whose receipt time is known at ``at``."""
        known = [
            version
            for version in self.versions.get(endpoint, ())
            if version.received_at <= at
        ]
        if not known:
            return None
        version = max(known, key=lambda item: item.received_at)
        return Reading(
            version.sample_id, version.room, version.at,
            version.inside_rh, version.outside_rh, version.door_minutes,
            version.received_at, version.original_inside_rh,
        )

    def endpoints(self) -> list[datetime]:
        return sorted(self.versions)

    def latest_visible_endpoint(self, at: datetime) -> datetime | None:
        candidates = [
            endpoint for endpoint in self.versions
            if any(version.received_at <= at for version in self.versions[endpoint])
        ]
        return max(candidates, default=None)


@dataclass(frozen=True)
class Skip:
    room: str
    shift_at: datetime | None
    reason: str

    def as_row(self) -> dict:
        return {
            "room": self.room,
            "shift_at": None if self.shift_at is None else self.shift_at.strftime(TIME_FORMAT),
            "reason": self.reason,
        }


@dataclass(frozen=True)
class DatasetSeries:
    rooms: dict[str, RoomSeries]
    cutoff: datetime
    late_count: int
    correction_count: int
    row_count: int

    def grid(self) -> list[datetime]:
        """Sorted distinct shift endpoints across every room."""
        return sorted(
            {
                endpoint
                for series in self.rooms.values()
                for endpoint in series.versions
            }
        )

    def issue_examples(self, issue_at: datetime) -> tuple[list[Example], list[Skip]]:
        """Freeze knowledge at the shift report published for ``issue_at``.

        Readings received within the on-time publication window (30 minutes
        past the handoff) count as known at issue time; later arrivals do not.
        The target uses the version available when the next shift report is
        published, i.e. eight hours after the target handoff plus the same
        window. Room/shifts with missing lagged readings or a missing target
        are skipped, never forward-filled.
        """
        examples: list[Example] = []
        skipped: list[Skip] = []
        knowledge_cutoff = issue_at + ON_TIME_GRACE
        target_at = issue_at + SHIFT
        scored_at = target_at + SHIFT + ON_TIME_GRACE
        for room, series in self.rooms.items():
            current = series.visible(knowledge_cutoff, issue_at)
            previous = series.visible(knowledge_cutoff, issue_at - SHIFT)
            if current is None or previous is None or previous.at != issue_at - SHIFT:
                skipped.append(Skip(room, issue_at,
                                    "发报时滞后读数尚未收到，已跳过该库房班次。"))
                continue
            target = series.visible(scored_at, target_at)
            if target is None:
                skipped.append(Skip(room, target_at,
                                    "目标交班八小时后仍未收到实测，未纳入评分。"))
                continue
            examples.append(Example(
                ShiftInputs(current, previous),
                target.inside_rh, target.received_at, target.corrected,
            ))
        examples.sort(key=lambda example: example.inputs.current.room)
        return examples, skipped

    def training_examples(self, issue_at: datetime) -> list[Example]:
        """Every scoreable room/shift whose result was published by ``issue_at``."""
        train: list[Example] = []
        for endpoint in self.grid():
            # The target report is only published 16h + the window after the
            # issue endpoint.
            if endpoint + SHIFT * 2 + ON_TIME_GRACE > issue_at:
                break
            examples, _ = self.issue_examples(endpoint)
            train.extend(examples)
        train.sort(key=lambda example: (example.inputs.current.at,
                                        example.inputs.current.room))
        return train

    def next_shift_inputs(self) -> tuple[list[ShiftInputs], list[Skip]]:
        """Forecast inputs at the dataset cutoff, one row per usable room."""
        inputs: list[ShiftInputs] = []
        skipped: list[Skip] = []
        for room, series in self.rooms.items():
            endpoint = series.latest_visible_endpoint(self.cutoff)
            if endpoint is None:
                skipped.append(Skip(room, None,
                                    "截止收到时间没有任何读数，无法预测。"))
                continue
            current = series.visible(self.cutoff, endpoint)
            previous = series.visible(self.cutoff, endpoint - SHIFT)
            if previous is None or previous.at != endpoint - SHIFT:
                skipped.append(Skip(room, endpoint,
                                    "缺少上一交班端点读数，滞后特征不完整，已跳过。"))
                continue
            inputs.append(ShiftInputs(current, previous))
        inputs.sort(key=lambda item: item.current.room)
        return inputs, skipped


def build_series(rows: list[dict]) -> DatasetSeries:
    rooms: dict[str, RoomSeries] = {}
    late_count = 0
    correction_count = 0
    for row in rows:
        sample_id = row["sample_id"]
        shift_at = parse_stamp(row["shift_at"], f"{sample_id} 的交班端点")
        if shift_at is None or shift_at.hour not in (0, 8, 16) or shift_at.minute:
            raise ValueError(f"{sample_id} 的班次端点应为 00:00、08:00 或 16:00。")
        received_at = parse_stamp(row.get("received_at"), f"{sample_id} 的收到时间")
        if received_at is None:
            # Legacy rows without an explicit receipt time are treated as
            # arriving promptly at the handoff itself.
            received_at = shift_at
        if received_at < shift_at:
            raise ValueError(f"{sample_id} 的收到时间不能早于交班端点。")
        original = row.get("original_inside_rh")
        version = ReadingVersion(
            sample_id, row["room"], shift_at,
            float(row["inside_rh"]), float(row["outside_rh"]),
            float(row["door_minutes"]), received_at,
            None if original is None else float(original),
        )
        series = rooms.setdefault(row["room"], RoomSeries(row["room"]))
        bucket = series.versions.setdefault(shift_at, [])
        if any(item.received_at == received_at for item in bucket):
            raise ValueError(
                f"{row['room']} 在 {shift_at:{TIME_FORMAT}} 的同一收到时间存在重复版本。"
            )
        bucket.append(version)
        if received_at > shift_at + ON_TIME_GRACE:
            late_count += 1
        if version.corrected:
            correction_count += 1

    if not rooms:
        raise ValueError("至少需要一个库房的交班读数。")

    for room, series in rooms.items():
        for bucket in series.versions.values():
            bucket.sort(key=lambda version: version.received_at)
        endpoints = series.endpoints()
        if len(endpoints) < 18:
            raise ValueError(f"{room} 至少需要 18 个交班端点（晚到记录可后续补齐）。")
        for earlier, later in zip(endpoints, endpoints[1:]):
            gap = later - earlier
            if gap <= timedelta(0):
                raise ValueError(f"{room} 的端点 {later:{TIME_FORMAT}} 重复或乱序。")
            if gap % SHIFT:
                raise ValueError(
                    f"{room} 的端点 {later:{TIME_FORMAT}} 不在 8 小时班次网格上。"
                )

    cutoff = max(
        version.received_at
        for series in rooms.values()
        for bucket in series.versions.values()
        for version in bucket
    )
    return DatasetSeries(
        rooms=rooms, cutoff=cutoff, late_count=late_count,
        correction_count=correction_count, row_count=len(rows),
    )
