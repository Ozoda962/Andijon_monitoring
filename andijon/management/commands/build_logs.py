import datetime
import math
from collections import defaultdict
from typing import Dict, List, Optional, Tuple
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from andijon.models import Datchik, Fizik_Korsatgichlar, DatchikFormula, Virtual_Korsatgichlar


def to_dt(s: str) -> Optional[datetime.datetime]:
    if not s:
        return None
    d = parse_datetime(s)
    if not d:
        return None
    if timezone.is_naive(d):
        d = timezone.make_aware(d, timezone.get_current_timezone())
    return d


def ensure_aware(dt: datetime.datetime) -> datetime.datetime:
    if timezone.is_naive(dt):
        return timezone.make_aware(dt, timezone.get_current_timezone())
    return dt


def floor_minutes(dt: datetime.datetime, minutes: int) -> datetime.datetime:
    m = (dt.minute // minutes) * minutes
    return dt.replace(minute=m, second=0, microsecond=0)

_ALLOWED_MATH = {
    "abs": abs,
    "min": min,
    "max": max,
    "round": round,
    "pow": pow,

    "sqrt": math.sqrt,
    "log": math.log,
    "ln": math.log,
    "log10": math.log10,
    "exp": math.exp,

    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,

    "pi": math.pi,
    "e": math.e,
    "math": math,
}


def safe_eval(expr: str, locals_dict: dict) -> Optional[float]:
    if not expr:
        return None
    try:
        v = eval(expr, {"__builtins__": {}}, {**_ALLOWED_MATH, **locals_dict})
        if isinstance(v, (tuple, list, dict, set)):
            return None
        if v is None:
            return None
        return float(v)
    except Exception:
        return None


def detect_kind(d: Datchik) -> str:
    t = (getattr(d, "nomi", "") or "").strip().lower()

    if t.startswith("sh/"):
        return "shelemer"
    if t.startswith("v/s"):
        return "vodosliv"
    if t.startswith("o.d-"):
        return "niveller"
    if "otves" in t:
        return "otves"
    if "byef" in t or "byev" in t:
        return "byef"

    return "piezometr"


# =========================================================
# BUCKET POLICY
# =========================================================

POLICY = {
    "piezometr": {"mode": "daily_last"},
    "byef":      {"mode": "daily_last"},
    "vodosliv":  {"mode": "per_day_hours", "hours": [0, 6, 12, 18, 23]},
    "otves":     {"mode": "per_day_hours", "hours": [0, 12]},
    "shelemer":  {"mode": "interval", "minutes": 15},
    "niveller":  {"mode": "interval", "minutes": 15},
}


# =========================================================
# RAW -> SNAPSHOTS
# =========================================================

def pick_snapshots(readings: List[Fizik_Korsatgichlar], kind: str) -> Dict[datetime.datetime, Dict[str, float]]:
    pol = POLICY.get(kind) or POLICY["piezometr"]
    mode = pol["mode"]

    bucket_map: Dict[datetime.datetime, Dict[str, Tuple[datetime.datetime, float]]] = defaultdict(dict)

    def put(bucket_ts: datetime.datetime, r: Fizik_Korsatgichlar):
        vt = (r.value_type or "").strip().lower()
        prev = bucket_map[bucket_ts].get(vt)
        if (prev is None) or (r.ts >= prev[0]):
            bucket_map[bucket_ts][vt] = (r.ts, r.raw_value)

    if mode == "daily_last":
        for r in readings:
            day = r.ts.date()
            bucket_ts = ensure_aware(datetime.datetime.combine(day, datetime.time(23, 59, 0)))
            put(bucket_ts, r)

    elif mode == "per_day_hours":
        hours = pol["hours"]
        window = datetime.timedelta(hours=2)

        readings_sorted = sorted(readings, key=lambda x: x.ts)
        days = sorted({r.ts.date() for r in readings_sorted})

        by_day = defaultdict(list)
        for r in readings_sorted:
            by_day[r.ts.date()].append(r)

        for day in days:
            day_readings = by_day[day]
            for h in hours:
                start = ensure_aware(datetime.datetime.combine(day, datetime.time(h, 0, 0)))
                end = start + window
                bucket_ts = start

                for r in day_readings:
                    if r.ts < start:
                        continue
                    if r.ts >= end:
                        break
                    put(bucket_ts, r)

    elif mode == "interval":
        minutes = pol["minutes"]
        for r in readings:
            bucket_ts = floor_minutes(r.ts, minutes)
            put(bucket_ts, r)

    return {bts: {vt: tv[1] for vt, tv in vmap.items()} for bts, vmap in bucket_map.items()}


# =========================================================
# RAW BASE POLICY
# =========================================================

RAW_BASE_FIELDS = {
    "bosim_kpa",
    "temperatura",
    "loyqa",
    "deformatsiya_x", "deformatsiya_y", "deformatsiya_z",
    "sina", "sinb",
    "temperatura_x", "temperatura_y", "temperatura_z",
}

def has_any_raw_base(snap: Dict[str, float]) -> bool:
    return any(snap.get(k) is not None for k in RAW_BASE_FIELDS)


# =========================================================
# LOG FIELDS
# =========================================================

LOG_FIELDS = [
    "bosim_kpa",
    "bosim_mpa",
    "bosim_m",
    "temperatura",
    "suv_sathi",
    "suv_sarfi",
    "suv_hajmi",
    "loyqa",
    "deformatsiya_x", "deformatsiya_y", "deformatsiya_z",
    "vektor_ogish_korsatgichi",
    "sina",
    "sinb",
    "temperatura_x", "temperatura_y", "temperatura_z",
]


# =========================================================
# X SOURCE POLICY
# =========================================================

BOSIM_ROOT = "bosim_kpa"

DERIVED_X_SOURCE = {
    "bosim_mpa": BOSIM_ROOT,
    "bosim_m":   BOSIM_ROOT,

    "suv_sathi": BOSIM_ROOT,
    "suv_sarfi": BOSIM_ROOT,
    "suv_hajmi": BOSIM_ROOT,
}


# =========================================================
# FIELD->PRIMARY VAR
# =========================================================

def primary_var_for_field(field: str) -> str:
    if field.endswith("_x"):
        return "x"
    if field.endswith("_y"):
        return "y"
    if field.endswith("_z"):
        return "z"
    return "x"


def build_eval_locals(locals_dict: dict) -> dict:
    ld = dict(locals_dict)
    if "x" in ld:
        ld["X"] = ld["x"]
    if "y" in ld:
        ld["Y"] = ld["y"]
    if "z" in ld:
        ld["Z"] = ld["z"]
    return ld


# =========================================================
# COMPUTE FIELD
# =========================================================

def compute_field(
    f: DatchikFormula,
    field: str,
    snap: Dict[str, float],
    locals_dict: dict,
) -> Optional[float]:
    expr = getattr(f, field, None)
    raw_val = snap.get(field)

    if field == "vektor_ogish_korsatgichi":
        dx = snap.get("deformatsiya_x")
        dy = snap.get("deformatsiya_y")
        dz = snap.get("deformatsiya_z")

        if expr:
            ld = dict(locals_dict)
            ld["x"] = float(dx) if dx is not None else 0.0
            ld["y"] = float(dy) if dy is not None else 0.0
            ld["z"] = float(dz) if dz is not None else 0.0
            ld = build_eval_locals(ld)
            return safe_eval(expr, ld)

        if dx is None or dy is None:
            return None
        return float(math.sqrt(float(dx) ** 2 + float(dy) ** 2))

    # formula yo'q -> raw
    if not expr:
        return float(raw_val) if raw_val is not None else None

    primary = primary_var_for_field(field)
    base_val = raw_val

    # agar raw yo'q bo'lsa: derived source
    if base_val is None:
        src = DERIVED_X_SOURCE.get(field)
        if src:
            base_val = locals_dict.get(src, snap.get(src))

    if base_val is None:
        return None

    ld = dict(locals_dict)

    # snap dagi deformatsiyalar
    dx = snap.get("deformatsiya_x")
    dy = snap.get("deformatsiya_y")
    dz = snap.get("deformatsiya_z")
    if dx is not None:
        ld["x"] = float(dx)
    if dy is not None:
        ld["y"] = float(dy)
    if dz is not None:
        ld["z"] = float(dz)

    # temperatura_x/y/z
    tx = snap.get("temperatura_x")
    ty = snap.get("temperatura_y")
    tz = snap.get("temperatura_z")
    if tx is not None and "temperatura_x" not in ld:
        ld["temperatura_x"] = float(tx)
    if ty is not None and "temperatura_y" not in ld:
        ld["temperatura_y"] = float(ty)
    if tz is not None and "temperatura_z" not in ld:
        ld["temperatura_z"] = float(tz)

    # asosiy x/y/z ni override
    ld[primary] = float(base_val)

    if snap.get(BOSIM_ROOT) is not None:
        ld[BOSIM_ROOT] = float(snap[BOSIM_ROOT])

    ld = build_eval_locals(ld)
    return safe_eval(expr, ld)


# =========================================================
# BUILD LOGS FROM SNAPSHOT (IMPORTANT CHANGE!)
# - Har snapshot uchun hamma formula bo'yicha log yaratadi
# - kind bo'yicha field cheklovi YO'Q
# =========================================================

def build_logs_from_snapshot(
    d: Datchik,
    sana: datetime.datetime,
    snap: Dict[str, float],
) -> List[Virtual_Korsatgichlar]:

    # hech bo'lmasa bitta raw bo'lsa ishlaymiz
    if not has_any_raw_base(snap):
        return []

    formulas = list(d.formulas.all().order_by("id"))
    if not formulas:
        return []

    A = float(getattr(d, "A", 0) or 0)
    B = float(getattr(d, "B", 0) or 0)
    C = float(getattr(d, "C", 0) or 0)
    D_ = float(getattr(d, "D", 0) or 0)

    logs: List[Virtual_Korsatgichlar] = []

    for f in formulas:
        locals_dict = {"A": A, "B": B, "C": C, "D": D_}

        # snap ni localsga kiritamiz
        for k, v in snap.items():
            if v is None:
                continue
            if isinstance(k, str) and k.isidentifier():
                try:
                    locals_dict[k] = float(v)
                except Exception:
                    pass

        log = Virtual_Korsatgichlar(formula=f, sana=sana)

        for field in LOG_FIELDS:
            val = compute_field(f, field, snap, locals_dict)
            setattr(log, field, val)

            # keyingi bosqichlar uchun
            if val is not None and isinstance(field, str) and field.isidentifier():
                locals_dict[field] = float(val)

        # logni "ochamiz": xohlasangiz hamma None bo'lsa ham qo'shib yuborish mumkin.
        # Odatda DB shishmasligi uchun hech bo'lmasa bitta qiymat bo'lsa saqlaymiz:
        if any(getattr(log, fld, None) is not None for fld in LOG_FIELDS if hasattr(log, fld)):
            logs.append(log)

    return logs


# =========================================================
# COMMAND
# =========================================================

class Command(BaseCommand):
    help = "Fizik_Korsatgichlar -> Virtual_Korsatgichlar (policy + formula)."

    def add_arguments(self, parser):
        parser.add_argument("--type", type=str, default="all",
                            help="all | piezometr | byef | vodosliv | shelemer | otves | niveller")
        parser.add_argument("--from", dest="from_dt", type=str, default="",
                            help="YYYY-MM-DD yoki YYYY-MM-DDTHH:MM:SS")
        parser.add_argument("--to", dest="to_dt", type=str, default="",
                            help="YYYY-MM-DD yoki YYYY-MM-DDTHH:MM:SS")
        parser.add_argument("--dry-run", action="store_true", help="DBga yozmaydi, faqat hisoblaydi")
        parser.add_argument("--limit", type=int, default=0, help="Test: nechta datchik (0=hammasi)")
        parser.add_argument("--force", action="store_true",
                            help="Oldin yozilganlarni tekshirmasdan ham yaratishga urinadi (conflict bo'lsa skip)")

    def handle(self, *args, **opts):
        kind_filter = (opts["type"] or "all").strip().lower()
        dry_run = bool(opts["dry_run"])
        limit = int(opts["limit"] or 0)
        force = bool(opts["force"])

        now = timezone.now()
        from_dt = to_dt(opts["from_dt"]) if opts["from_dt"] else (now - datetime.timedelta(days=2))
        to_dt_ = to_dt(opts["to_dt"]) if opts["to_dt"] else now

        if not from_dt or not to_dt_ or from_dt >= to_dt_:
            self.stdout.write(self.style.ERROR("Vaqt oralig'i xato: --from < --to bo'lishi kerak"))
            return

        datchiks = list(Datchik.objects.all().prefetch_related("formulas"))
        if limit > 0:
            datchiks = datchiks[:limit]

        bulk_logs: List[Virtual_Korsatgichlar] = []
        touched_datchiks = 0

        for d in datchiks:
            kind = detect_kind(d)
            if kind_filter != "all" and kind != kind_filter:
                continue

            formulas = list(d.formulas.all().order_by("id"))
            if not formulas:
                continue

            readings = list(
                Fizik_Korsatgichlar.objects.filter(datchik=d, ts__gte=from_dt, ts__lt=to_dt_).order_by("ts")
            )
            if not readings:
                continue

            snaps = pick_snapshots(readings, kind)
            if not snaps:
                continue

            # ✅ TO'G'RI EXISTING CHECK: (formula_id, sana)
            existing_pairs = set()
            if not force:
                formula_ids = [f.id for f in formulas]
                existing_pairs = set(
                    Virtual_Korsatgichlar.objects.filter(
                        formula_id__in=formula_ids,
                        sana__gte=from_dt,
                        sana__lt=to_dt_
                    ).values_list("formula_id", "sana")
                )

            created_here = 0
            for sana, snap in snaps.items():
                # har formula uchun alohida tekshiramiz
                logs = build_logs_from_snapshot(d, sana, snap)
                if not logs:
                    continue

                for log in logs:
                    if (not force) and ((log.formula_id, log.sana) in existing_pairs):
                        continue
                    bulk_logs.append(log)
                    created_here += 1

            if created_here:
                touched_datchiks += 1

        if dry_run:
            self.stdout.write(self.style.WARNING(
                f"[DRY RUN] Yaratiladigan loglar: {len(bulk_logs)} | Datchiklar: {touched_datchiks}"
            ))
            return

        if bulk_logs:
            with transaction.atomic():
                Virtual_Korsatgichlar.objects.bulk_create(bulk_logs, ignore_conflicts=True)

        self.stdout.write(self.style.SUCCESS(
            f"✅ Datchiklar: {touched_datchiks} ta, Loglar: {len(bulk_logs)} ta yaratildi"
        ))
