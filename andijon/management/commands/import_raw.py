import os
import re
import datetime
from typing import Optional, Tuple, List, Dict
from collections import defaultdict

from django.core.management.base import BaseCommand
from django.utils.dateparse import parse_datetime
from django.db import transaction
from django.utils import timezone

from andijon.management.commands.csv_reader import read_csv_file
from andijon.models import Datchik, Fizik_Korsatgichlar, DataloggerChannel


# =========================================================
# BUILD LOG GA MOS TYPES
# =========================================================
ALLOWED_RAW_TYPES = {
    "bosim_kpa",
    "temperatura",
    "deformatsiya_x",
    "deformatsiya_y",
    "deformatsiya_z",
    "loyqa",
    "sina",
    "sinb",
    "temperatura_x",
    "temperatura_y",
    "temperatura_z",
}


def normalize_vtype(vtype: str) -> str:
    v = (vtype or "").strip().lower()
    if v == "bosim":
        return "bosim_kpa"
    return v


def norm(s) -> str:
    return str(s).strip().lower() if s is not None else ""


def clean_col(col: str) -> str:
    return str(col).strip().replace('"', "")


def to_float_or_none(val):
    if val is None:
        return None
    s = str(val).strip()
    if s == "" or s == "-":
        return None
    up = s.upper().strip()
    if up in {"N.C.", "N.C", "NAN", "  NAN"}:
        return None
    try:
        return float(s)
    except Exception:
        return None


def ensure_aware(dt: datetime.datetime) -> datetime.datetime:
    if timezone.is_naive(dt):
        return timezone.make_aware(dt, timezone.get_current_timezone())
    return dt


def parse_dt(val) -> Optional[datetime.datetime]:
    if not val:
        return None
    s = str(val).strip()
    if not s:
        return None

    dt = parse_datetime(s)
    if dt:
        return ensure_aware(dt)

    s2 = s.replace("/", "-")
    dt = parse_datetime(s2)
    if dt:
        return ensure_aware(dt)

    fmts = [
        "%Y/%m/%d %H:%M:%S",
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S",
        "%Y/%m/%d %H:%M",
        "%Y-%m-%d %H:%M",
    ]
    for f in fmts:
        try:
            return ensure_aware(datetime.datetime.strptime(s, f))
        except Exception:
            pass
    for f in fmts:
        try:
            return ensure_aware(datetime.datetime.strptime(s2, f))
        except Exception:
            pass
    return None


def is_csv(fn: str) -> bool:
    return fn.lower().endswith(".csv")


# =========================================================
# DETECT MODE / HEADER
# =========================================================
def detect_mode(rows) -> Optional[str]:
    for r in rows[:120]:
        if not r:
            continue
        first = norm(r[0])
        if first in ("date time", "datetime"):
            return "wired"
        if first in ("date-and-time", "date-and-time ", "datetime"):
            return "wireless"
    return None


def find_header(rows, mode: str):
    header = None
    start = 0
    for i, r in enumerate(rows):
        if not r:
            continue
        first = norm(r[0])
        if mode == "wired" and first in ("date time", "datetime"):
            header = r
            start = i + 1
            break
        if mode == "wireless" and first in ("date-and-time", "date-and-time ", "datetime"):
            header = r
            start = i + 1
            break
    return header, start


# =========================================================
# SIMLI (GENERAL)
# =========================================================
GEN_RE = re.compile(
    r"^(?P<title>.+?)\s+(?P<kind>bosimi|bosim|bosim\[\w+\]|temp|loyqa|loyqaligi)$",
    re.IGNORECASE
)


def parse_general_column(col: str) -> Optional[Tuple[str, str]]:
    m = GEN_RE.match(col.strip())
    if not m:
        return None
    title = m.group("title").strip()
    kind = m.group("kind").strip().lower()

    if kind == "temp":
        return title, "temperatura"
    if kind in ("loyqa", "loyqaligi"):
        return title, "loyqa"
    return title, "bosim_kpa"


# =========================================================
# SIMSIZ: 3 TUR
# =========================================================

# 1) VW: freqInHz-...-VW-Ch1 / thermResInOhms-...-VW-Ch1
VW_RE = re.compile(r"^(freqInHz|thermResInOhms|freqSqInDigit)-(\d+)-VW-(Ch\d+)$", re.IGNORECASE)


def parse_vw_column(col: str) -> Optional[Tuple[str, str, str]]:
    c = clean_col(col)
    m = VW_RE.match(c)
    if not m:
        return None
    signal, node_id, ch = m.groups()
    return signal.lower(), node_id.strip(), ch.lower()  # ch1


def vw_to_channel_and_type(signal: str, ch: str) -> Optional[Tuple[str, str]]:
    # freqSqInDigit keraksiz -> skip
    if signal == "freqsqdigit":
        return None
    if signal == "freqinhz":
        return f"{ch}_bosim", "bosim_kpa"
    if signal == "thermresinohms":
        return f"{ch}_temp", "temperatura"
    return None


# 2) 4ANL: type-... / value-...
TYPE_RE = re.compile(r"^type-(\d+)-Ch(\d+)$", re.IGNORECASE)
ENG_RE  = re.compile(r"^eng-(\d+)-Ch(\d+)$", re.IGNORECASE)
VAL_RE  = re.compile(r"^value-(\d+)-Ch(\d+)$", re.IGNORECASE)


def is_type_or_eng(col: str) -> bool:
    c = clean_col(col)
    return (TYPE_RE.match(c) is not None) or (ENG_RE.match(c) is not None)


def parse_value_column(col: str) -> Optional[Tuple[str, str]]:
    c = clean_col(col)
    m = VAL_RE.match(c)
    if not m:
        return None
    node_id = m.group(1)
    ch = f"ch{int(m.group(2))}"
    return node_id, ch.lower()


# 3) DIG: SensorN-...-Temp / SensorN-...-Ch1
DIG_RE = re.compile(r"^Sensor(\d+)-(\d+)-(Temp|Ch(\d+))$", re.IGNORECASE)


def parse_dig_column(col: str) -> Optional[Tuple[int, str, str]]:
    """
    returns (sensor_no, node_id, channel_key)
    channel_key: temp | ch1 | ch2 ...
    """
    c = clean_col(col)
    m = DIG_RE.match(c)
    if not m:
        return None
    sensor_no = int(m.group(1))
    node_id = m.group(2)
    tail = m.group(3).lower()

    if tail == "temp":
        return sensor_no, node_id, "temp"

    chn = int(m.group(4))
    ch = f"ch{chn}".lower()
    return sensor_no, node_id, ch


# =========================================================
# DB CHANNEL MAP
# =========================================================
def build_channel_map() -> Dict[Tuple[str, str], List[Tuple[Datchik, str]]]:
    m = defaultdict(list)
    for c in DataloggerChannel.objects.select_related("datchik").all():
        key = (str(c.node_id).strip(), str(c.channel).strip().lower())
        vt = normalize_vtype(c.value_type)
        m[key].append((c.datchik, vt))
    return m


def emit_by_mapping(
    bulk: list,
    channel_map: dict,
    node_id: str,
    channel_candidates: List[str],
    expected_vtype: Optional[str],
    ts: datetime.datetime,
    value: float,
    src_name: str,
):
    """
    - channel_candidates: bir nechta channel nomini sinash mumkin (masalan VW uchun ch1_bosim, keyin ch1)
    - expected_vtype berilsa: faqat shu type mos kelganda yozadi
    """
    node_id = str(node_id).strip()

    for ch in channel_candidates:
        key = (node_id, str(ch).strip().lower())
        mappings = channel_map.get(key, [])
        if not mappings:
            continue

        for d, vtype in mappings:
            vtype = normalize_vtype(vtype)
            if expected_vtype and vtype != expected_vtype:
                continue
            if vtype not in ALLOWED_RAW_TYPES:
                continue

            bulk.append(Fizik_Korsatgichlar(
                datchik=d,
                ts=ts,
                value_type=vtype,
                raw_value=value,
                source_file=src_name,
            ))
        # faqat shu "channel" topilgach boshqa variantlarni sinamaymiz
        break


# =========================================================
# COMMAND
# =========================================================
class Command(BaseCommand):
    help = "CSV (simli+simsiz 3 tur) -> Fizik_Korsatgichlar import."

    def add_arguments(self, parser):
        parser.add_argument("path", type=str, help="CSV file path yoki folder path")
        parser.add_argument("--folder", action="store_true", help="Path folder bo'lsa shuni qo'ying")
        parser.add_argument("--today-only", action="store_true", help="Faqat bugun modified bo'lgan fayllar")
        parser.add_argument("--limit", type=int, default=0, help="Test: nechta fayl import qilinsin (0=hammasi)")

    def handle(self, *args, **opts):
        base_path = opts["path"]
        is_folder = bool(opts["folder"])
        today_only = bool(opts["today_only"])
        limit = int(opts["limit"] or 0)

        global_datchik_map = {d.nomi.strip().lower(): d for d in Datchik.objects.all()}
        channel_map = build_channel_map()

        paths: list[str] = []
        if is_folder:
            if not os.path.isdir(base_path):
                self.stdout.write(self.style.ERROR("Folder topilmadi"))
                return
            for root, _, files in os.walk(base_path):
                for fn in files:
                    if not is_csv(fn):
                        continue
                    fp = os.path.join(root, fn)
                    if today_only:
                        mt = datetime.date.fromtimestamp(os.path.getmtime(fp))
                        if mt != datetime.date.today():
                            continue
                    paths.append(fp)
        else:
            if not os.path.isfile(base_path):
                self.stdout.write(self.style.ERROR("File topilmadi"))
                return
            paths = [base_path]

        paths.sort(key=lambda p: os.path.getmtime(p))
        if limit > 0:
            paths = paths[:limit]

        total_raw = 0
        total_files = 0

        for fpath in paths:
            rows = read_csv_file(fpath)
            if not rows:
                continue

            mode = detect_mode(rows)
            if not mode:
                self.stdout.write(self.style.WARNING(f"Format aniqlanmadi: {os.path.basename(fpath)}"))
                continue

            header, start = find_header(rows, mode)
            if not header:
                self.stdout.write(self.style.WARNING(f"Header topilmadi: {os.path.basename(fpath)}"))
                continue

            bulk: list[Fizik_Korsatgichlar] = []
            src_name = os.path.basename(fpath)

            header_clean = [clean_col(h) for h in header]

            for row in rows[start:]:
                if not row:
                    continue

                record = {header_clean[i]: (row[i] if i < len(row) else None) for i in range(len(header_clean))}

                dt_raw = (
                    record.get("Date Time")
                    or record.get("datetime")
                    or record.get("Date-and-time")
                    or record.get("Date-and-Time")
                    or record.get("date time")
                    or record.get("DateTime")
                )
                ts = parse_dt(dt_raw)
                if not ts:
                    continue

                # ===================== SIMLI =====================
                if mode == "wired":
                    for col, val in record.items():
                        if not col:
                            continue
                        c0 = norm(col)
                        if c0 in ("date time", "datetime", "battery[v]", "temperature", "humidity"):
                            continue

                        v = to_float_or_none(val)
                        if v is None:
                            continue

                        g = parse_general_column(str(col))
                        if not g:
                            continue

                        d_name, vtype = g
                        d = global_datchik_map.get(d_name.strip().lower())
                        if not d:
                            continue
                        if vtype not in ALLOWED_RAW_TYPES:
                            continue

                        bulk.append(Fizik_Korsatgichlar(
                            datchik=d, ts=ts, value_type=vtype, raw_value=v, source_file=src_name
                        ))
                    continue

                # ===================== SIMSIZ =====================
                if mode == "wireless":
                    for col, val in record.items():
                        if not col:
                            continue

                        c0 = norm(col)
                        if c0 in ("date-and-time", "date-and-time ", "datetime"):
                            continue

                        # 4ANL meta ustunlar
                        if is_type_or_eng(col):
                            continue

                        v = to_float_or_none(val)
                        if v is None:
                            continue

                        # --- A) VW ---
                        vw = parse_vw_column(col)
                        if vw:
                            signal, node_id, ch = vw
                            mapped = vw_to_channel_and_type(signal, ch)
                            if not mapped:
                                continue
                            mapped_channel, expected_vtype = mapped

                            # VW da asosiysi: ch1_bosim/ch1_temp
                            # agar DBda eski holatda ch1 bo'lib qolgan bo'lsa fallback:
                            emit_by_mapping(
                                bulk, channel_map,
                                node_id=node_id,
                                channel_candidates=[mapped_channel, ch],
                                expected_vtype=expected_vtype,
                                ts=ts, value=v, src_name=src_name
                            )
                            continue

                        # --- B) 4ANL ---
                        pv = parse_value_column(col)
                        if pv:
                            node_id, ch = pv
                            emit_by_mapping(
                                bulk, channel_map,
                                node_id=node_id,
                                channel_candidates=[ch],
                                expected_vtype=None,
                                ts=ts, value=v, src_name=src_name
                            )
                            continue

                        # --- C) DIG (tiltmeter) ---
                        dg = parse_dig_column(col)
                        if dg:
                            sensor_no, node_id, ch = dg

                            # MUHIM: tiltmetrda sensorlar takrorlanadi,
                            # shuning uchun faqat sensorli channel ishlatiladi!
                            sensor_channel = f"sensor{sensor_no}_{ch}"  # sensor1_ch1, sensor2_temp, ...

                            emit_by_mapping(
                                bulk, channel_map,
                                node_id=node_id,
                                channel_candidates=[sensor_channel],
                                expected_vtype=None,
                                ts=ts, value=v, src_name=src_name
                            )
                            continue

            if bulk:
                with transaction.atomic():
                    Fizik_Korsatgichlar.objects.bulk_create(bulk, ignore_conflicts=True)
                total_raw += len(bulk)
                total_files += 1
                self.stdout.write(self.style.SUCCESS(f"✅ {src_name}: {len(bulk)} RAW"))
            else:
                self.stdout.write(self.style.WARNING(f"⚠️ {src_name}: RAW topilmadi"))

        self.stdout.write(self.style.SUCCESS(
            f"Jami fayl: {total_files}, Jami RAW: {total_raw} (dublikatlar skip)"
        ))
