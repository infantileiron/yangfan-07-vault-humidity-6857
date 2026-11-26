"""Reproduce six underground rooms over a continuous November shift log.

A handful of readings arrive a shift late and one endpoint is corrected in a
later import batch. Every row carries an explicit receipt time so the
point-in-time backtest can reproduce what was known at each publication.
"""

from datetime import datetime, timedelta
from math import sin
from random import Random


def demo_rows() -> list[dict]:
    rng = Random(77208)
    starting = datetime(2026, 11, 12, 0, 0)
    rooms = (
        ("C01 票证盒架", 53, 12, 51),
        ("C02 地图长卷", 65, 23, 56),
        ("C03 套片抽屉", 54, 10, 50),
        ("C04 海报平柜", 58, 19, 52),
        ("C05 装订纸样", 52, 7, 50),
        ("C06 包装底片", 49, 5, 43),
    )
    state = {room: humidity for room, humidity, _, _ in rooms}
    rows = []
    shifts = 41
    # (room index 1-based, phase) -> extra delay before the reading is received.
    late_delays = {
        (2, 30): timedelta(hours=9, minutes=40),
        (4, 33): timedelta(hours=8, minutes=25),
        (5, 36): timedelta(hours=10, minutes=10),
    }
    for phase in range(shifts):
        stamp = starting + timedelta(hours=8 * phase)
        outdoor = 62 + 13 * sin(phase / 3.7) + rng.gauss(0, 2.5)
        for room_number, (room, _, door_average, base) in enumerate(rooms, 1):
            door = max(0, door_average + (8 if stamp.hour == 8 else -4) + rng.gauss(0, 5))
            last = state[room]
            if phase == shifts - 1 and room_number == 2:
                door = 42
            if phase == shifts - 1 and room_number == 6:
                door = 4

            received = stamp + late_delays.get((room_number, phase), timedelta(minutes=12))
            rows.append({
                "sample_id": f"CQ-{room_number:02d}-{phase + 1:02d}",
                "room": room,
                "shift_at": stamp.strftime("%Y-%m-%d %H:%M"),
                "inside_rh": round(last, 2),
                "outside_rh": round(outdoor, 2),
                "door_minutes": round(door, 2),
                "received_at": received.strftime("%Y-%m-%d %H:%M"),
                "original_inside_rh": None,
            })
            cycle = {0: 0.8, 8: 1.2, 16: -1.5}[stamp.hour]
            state[room] = (
                0.75 * last + 0.25 * base + 0.18 * (outdoor - 60) +
                0.18 * door + cycle + rng.gauss(0, 0.72)
            )

    # C03 phase 28 was first mis-transcribed; the correction arrives two shifts
    # later and keeps the original reading for the audit trail.
    target_room = 3
    target_phase = 28
    target = next(
        row for row in rows
        if row["sample_id"] == f"CQ-{target_room:02d}-{target_phase + 1:02d}"
    )
    target_shift = datetime.strptime(target["shift_at"], "%Y-%m-%d %H:%M")
    corrected = {
        **target,
        "sample_id": f"CQ-{target_room:02d}-{target_phase + 1:02d}-R1",
        "original_inside_rh": target["inside_rh"],
        "inside_rh": round(target["inside_rh"] + 1.7, 2),
        "received_at": (target_shift + timedelta(hours=17, minutes=35)).strftime("%Y-%m-%d %H:%M"),
    }
    rows.append(corrected)
    return rows
