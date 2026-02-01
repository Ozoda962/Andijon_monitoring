import csv
import os
from typing import Iterator


def read_csv_file(path: str) -> list[list[str]]:
    if not os.path.isfile(path):
        return []

    rows: list[list[str]] = []
    with open(path, mode="r", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        for row in reader:
            if not row:
                continue
            if all((c is None or str(c).strip() == "") for c in row):
                continue
            rows.append([c.strip() if isinstance(c, str) else c for c in row])
    return rows


def find_header_index(rows: list[list[str]], header_first_cell: str = "Date Time") -> int | None:
    for i, row in enumerate(rows):
        if row and str(row[0]).strip() == header_first_cell:
            return i
    return None


def iter_records(rows: list[list[str]], header_first_cell: str = "Date Time") -> Iterator[dict]:
    """
    Header'ni topadi va keyingi qatorlarni dict ko'rinishida beradi:
      {"Date Time": "...", "PO-45 bosim": "...", ...}
    """
    hidx = find_header_index(rows, header_first_cell=header_first_cell)
    if hidx is None:
        return

    header = rows[hidx]
    for row in rows[hidx + 1:]:
        if not row:
            continue
        yield {header[i]: (row[i] if i < len(row) else None) for i in range(len(header))}
