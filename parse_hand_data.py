#!/usr/bin/env python3
from __future__ import annotations

import argparse
import csv
import json
import re
import struct
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Iterable


HEADER = (0xAA, 0x55, 0x03, 0x99)
SENSOR_TYPE_NAMES = {
    0x01: "LH",
    0x02: "RH",
    0x03: "LF",
    0x04: "RF",
    0x05: "WB",
}
HAND_SIDE_BY_SENSOR_TYPE = {
    0x01: "L",
    0x02: "R",
}
LEFT_HAND_LAYOUTS = {
    "little_finger_pressure": [
        [31, 30, 29],
        [15, 14, 13],
        [255, 254, 253],
        [239, 238, 237],
    ],
    "ring_finger_pressure": [
        [28, 27, 26],
        [12, 11, 10],
        [252, 251, 250],
        [236, 235, 234],
    ],
    "middle_finger_pressure": [
        [25, 24, 23],
        [9, 8, 7],
        [249, 248, 247],
        [233, 232, 231],
    ],
    "index_finger_pressure": [
        [22, 21, 20],
        [6, 5, 4],
        [246, 245, 244],
        [230, 229, 228],
    ],
    "thumb_pressure": [
        [19, 18, 17],
        [3, 2, 1],
        [243, 242, 241],
        [227, 226, 225],
    ],
    "little_finger_flexion": [[222]],
    "ring_finger_flexion": [[219]],
    "middle_finger_flexion": [[216]],
    "index_finger_flexion": [[213]],
    "thumb_flexion": [[210]],
    "palm": [
        [207, 206, 205, 204, 203, 202, 201, 200, 199, 198, 197, 196],
        [191, 190, 189, 188, 187, 186, 185, 184, 183, 182, 181, 180, 179, 178, 177],
        [175, 174, 173, 172, 171, 170, 169, 168, 167, 166, 165, 164, 163, 162, 161],
        [159, 158, 157, 156, 155, 154, 153, 152, 151, 150, 149, 148, 147, 146, 145],
        [143, 142, 141, 140, 139, 138, 137, 136, 135, 134, 133, 132, 131, 130, 129],
    ],
}
LEFT_HAND_DOCUMENTED_INDICES = {
    sensor_index
    for layout in LEFT_HAND_LAYOUTS.values()
    for row in layout
    for sensor_index in row
}


@dataclass
class Metrics:
    pressure: int
    area: int
    max: int
    min: int
    avg: float


@dataclass
class Sample:
    source: str
    frame_index: int | None
    sensor_type_id: int | None
    sensor_type_name: str | None
    hand: str | None
    timestamp: str | None
    date: str | None
    assessment_id: str | None
    sample_type: str | None
    values: list[int]
    metrics: Metrics
    imu_floats: list[float] | None
    imu_raw_hex: str | None


def compute_metrics(values: Iterable[int]) -> Metrics:
    values = list(values)
    nonzero = [value for value in values if value > 0]
    pressure = sum(values)
    area = len(nonzero)
    peak = max(nonzero) if nonzero else 0
    floor = min(nonzero) if nonzero else 0
    avg = round((pressure / area), 2) if area else 0.0
    return Metrics(pressure=pressure, area=area, max=peak, min=floor, avg=avg)


def parse_int_list(raw: str) -> list[int]:
    raw = raw.strip()
    if not raw:
        return []
    return [int(part.strip()) for part in raw.strip("[]").split(",") if part.strip()]


def values_for_indices(values: list[int], indices: Iterable[int]) -> list[int]:
    return [values[index] for index in indices if 0 <= index < len(values)]


def map_grid(values: list[int], layout: list[list[int]]) -> dict:
    grid_values = [[values[index] if 0 <= index < len(values) else None for index in row] for row in layout]
    flat_values = [value for row in grid_values for value in row if value is not None]
    return {
        "sensor_indices": layout,
        "values": grid_values,
        "metrics": asdict(compute_metrics(flat_values)),
    }


def map_left_hand(values: list[int]) -> dict:
    documented_nonzero = [
        {"sensor_index": index, "value": values[index]}
        for index in sorted(LEFT_HAND_DOCUMENTED_INDICES)
        if values[index] > 0
    ]
    undocumented_nonzero = [
        {"sensor_index": index, "value": value}
        for index, value in enumerate(values)
        if value > 0 and index not in LEFT_HAND_DOCUMENTED_INDICES
    ]
    return {
        "regions": {name: map_grid(values, layout) for name, layout in LEFT_HAND_LAYOUTS.items()},
        "documented_sensor_count": len(LEFT_HAND_DOCUMENTED_INDICES),
        "documented_nonzero_points": documented_nonzero,
        "undocumented_nonzero_points": undocumented_nonzero,
    }


def parse_csv_file(path: Path) -> list[Sample]:
    samples: list[Sample] = []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        for row_index, row in enumerate(reader):
            for hand_key, hand_name in (("HL", "L"), ("HR", "R")):
                values = parse_int_list(row.get(f"{hand_key}_data", ""))
                if not values:
                    continue
                samples.append(
                    Sample(
                        source="csv",
                        frame_index=row_index,
                        sensor_type_id=None,
                        sensor_type_name=f"{hand_key}_CSV",
                        hand=hand_name,
                        timestamp=row.get("timestamp"),
                        date=row.get("date"),
                        assessment_id=row.get("assessment_id"),
                        sample_type=row.get("sample_type"),
                        values=values,
                        metrics=compute_metrics(values),
                        imu_floats=None,
                        imu_raw_hex=None,
                    )
                )
    return samples


def find_headers(tokens: list[int]) -> list[int]:
    return [
        index
        for index in range(len(tokens) - 3)
        if tuple(tokens[index : index + 4]) == HEADER
    ]


def parse_txt_file(path: Path) -> list[Sample]:
    raw_text = path.read_text(encoding="utf-8", errors="ignore")
    tokens = [int(token, 16) for token in re.findall(r"\b[0-9A-Fa-f]{2}\b", raw_text)]
    headers = find_headers(tokens)
    samples: list[Sample] = []
    header_index = 0

    while header_index < len(headers) - 1:
        first_start = headers[header_index]
        second_start = headers[header_index + 1]
        first = tokens[first_start:second_start]

        if len(first) != 134 or first[4] != 0x01:
            header_index += 1
            continue

        if header_index + 2 < len(headers):
            frame_end = headers[header_index + 2]
        else:
            frame_end = len(tokens)

        second = tokens[second_start:frame_end]
        if len(second) != 150 or second[4] != 0x02 or second[5] != first[5]:
            header_index += 1
            continue

        values = first[6:] + second[6:134]
        imu_bytes = bytes(second[134:150])
        samples.append(
            Sample(
                source="txt",
                frame_index=len(samples),
                sensor_type_id=first[5],
                sensor_type_name=SENSOR_TYPE_NAMES.get(first[5], f"0x{first[5]:02X}"),
                hand=HAND_SIDE_BY_SENSOR_TYPE.get(first[5]),
                timestamp=None,
                date=None,
                assessment_id=None,
                sample_type=None,
                values=values,
                metrics=compute_metrics(values),
                imu_floats=list(struct.unpack("<4f", imu_bytes)),
                imu_raw_hex=imu_bytes.hex(" ").upper(),
            )
        )
        header_index += 2

    return samples


def detect_format(path: Path, source_format: str) -> str:
    if source_format != "auto":
        return source_format
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return "csv"
    if suffix == ".txt":
        return "txt"
    raise ValueError(f"Cannot auto-detect format for: {path}")


def sample_to_dict(sample: Sample, include_values: bool, include_left_hand_map: bool) -> dict:
    payload = asdict(sample)
    payload["metrics"] = asdict(sample.metrics)
    if not include_values:
        payload["value_count"] = len(sample.values)
        payload["nonzero_indices"] = [index for index, value in enumerate(sample.values) if value > 0]
        payload.pop("values")
    if include_left_hand_map and sample.hand == "L":
        payload["left_hand_map"] = map_left_hand(sample.values)
    return payload


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Read left/right hand sensor data from protocol TXT or official CSV export."
    )
    parser.add_argument("path", type=Path, help="Input .txt or .csv file")
    parser.add_argument(
        "--format",
        choices=("auto", "txt", "csv"),
        default="auto",
        help="Input format, defaults to file extension detection",
    )
    parser.add_argument(
        "--hand",
        choices=("L", "R", "both"),
        default="both",
        help="Filter CSV output by hand side",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=3,
        help="Maximum number of samples to print",
    )
    parser.add_argument(
        "--full-values",
        action="store_true",
        help="Include all 256 sensor values in the output",
    )
    parser.add_argument(
        "--map-left-hand",
        action="store_true",
        help="Map documented left-hand points from PDF pages 7/8 back to palm and finger regions",
    )
    args = parser.parse_args()

    file_format = detect_format(args.path, args.format)
    if file_format == "csv":
        samples = parse_csv_file(args.path)
        if args.hand != "both":
            samples = [sample for sample in samples if sample.hand == args.hand]
    else:
        samples = parse_txt_file(args.path)

    output = {
        "path": str(args.path),
        "format": file_format,
        "sample_count": len(samples),
        "samples": [
            sample_to_dict(
                sample,
                include_values=args.full_values,
                include_left_hand_map=args.map_left_hand,
            )
            for sample in samples[: args.limit]
        ],
    }
    print(json.dumps(output, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
