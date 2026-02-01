from django.contrib import admin
import os
import json
import datetime
from django import forms
from django.conf import settings
from django.contrib import messages
from django.db.models import Avg, Sum
from django.db.models.functions import TruncDay, TruncMonth
from django.http import HttpResponse
from django.shortcuts import get_object_or_404
from django.template.response import TemplateResponse
from django.urls import path, reverse
from django.utils import timezone
from django.utils.safestring import mark_safe
from django.utils.translation import gettext_lazy as _

from openpyxl import load_workbook
from unfold.admin import ModelAdmin

from modeltranslation.admin import (
    TranslationAdmin,
    TranslationTabularInline,
)

from .models import (
    VALUE_TYPE_UNITS,
    Qurilmalar,
    Joylashuv,
    QurilmaJoylashuv,
    Seksiya,
    Datchik,
    DatchikFormula,
    Virtual_Korsatgichlar,
    DataloggerChannel,
    Fizik_Korsatgichlar,
    WeatherLog,
    VirtualKorsatgich,
    FizikKorsatgich,
    QurilmaSeksiya,
)

# =========================================================
# 1) AUTH (User/Group) ni ADMINdan butunlay yashirish
# =========================================================
try:
    from django.contrib.auth.models import Group
    admin.site.unregister(Group)
except Exception:
    pass

try:
    from django.contrib.auth import get_user_model
    User = get_user_model()
    admin.site.unregister(User)
except Exception:
    pass

# =========================================================
# 2) Celery Beat modellarini ham admin indexdan yashirish
# =========================================================
HIDE_APPS = {"auth", "django_celery_beat"}


class UnfoldTranslationAdmin(TranslationAdmin, ModelAdmin):
    pass


# =========================================================
# Datchik turini nomidan aniqlash
# =========================================================
def detect_kind_from_name(nomi: str) -> str:
    t = (nomi or "").strip().lower()
    if t.startswith("sh/") or t.startswith("sh.d-"):
        return "shelemer"
    if t.startswith("v/s"):
        return "vodosliv"
    if t.startswith("o.d-"):
        return "niveller"
    if "otves" in t:
        return "otves"
    parts = t.split("-")
    if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
        return "atves"
    if "byef" in t or "byev" in t:
        return "byef"
    return "piezometr"


def detect_kind(obj: Datchik) -> str:
    return detect_kind_from_name(getattr(obj, "nomi", ""))


def iso_date_default(value: str, fallback: datetime.date) -> str:
    try:
        if value:
            datetime.date.fromisoformat(value)
            return value
    except Exception:
        pass
    return str(fallback)


# =========================================================
# Excel export
# =========================================================
def export_logs_to_excel_template(request, queryset, template_path: str, filename: str):
    if not os.path.exists(template_path):
        return HttpResponse(f"Template topilmadi: {template_path}", status=404)

    wb = load_workbook(template_path)
    ws = wb.active

    META = {
        "datchik": "B2",
        "qurilma": "B3",
        "joylashuv": "B4",
        "seksiya": "B5",
        "date_from": "E3",
        "date_to": "E4",
    }
    DATA_START_ROW = 8

    COLUMNS = [
        ("sana", "A"),
        ("bosim_kpa", "B"),
        ("bosim_mpa", "C"),
        ("bosim_m", "D"),
        ("temperatura", "E"),
        ("suv_sathi", "F"),
        ("suv_sarfi", "G"),
        ("loyqa", "H"),
        ("deformatsiya_x", "I"),
        ("deformatsiya_y", "J"),
        ("deformatsiya_z", "K"),
        ("temperatura_x", "L"),
        ("temperatura_y", "M"),
        ("temperatura_z", "N"),
        ("sina", "O"),
        ("sinb", "P"),
        ("vektor_ogish_korsatgichi", "Q"),
        ("suv_hajmi", "R"),
    ]

    first = queryset.select_related(
        "formula", "formula__datchik",
        "formula__datchik__qurilma",
        "formula__datchik__joylashuv",
        "formula__datchik__seksiya",
    ).first()

    if first and first.formula and first.formula.datchik:
        d = first.formula.datchik
        ws[META["datchik"]] = d.nomi
        ws[META["qurilma"]] = getattr(d.qurilma, "nomi", "") if d.qurilma else ""
        ws[META["joylashuv"]] = getattr(d.joylashuv, "nomi", "") if d.joylashuv else ""
        ws[META["seksiya"]] = getattr(d.seksiya, "nomi", "") if d.seksiya else ""
    else:
        ws[META["datchik"]] = "—"

    date_from = request.GET.get("sana__date__gte") or request.GET.get("sana__gte") or request.GET.get("from") or ""
    date_to = request.GET.get("sana__date__lte") or request.GET.get("sana__lte") or request.GET.get("to") or ""
    if date_from:
        ws[META["date_from"]] = date_from
    if date_to:
        ws[META["date_to"]] = date_to

    row = DATA_START_ROW
    for log in queryset.iterator(chunk_size=5000):
        for field, col in COLUMNS:
            val = getattr(log, field, None)
            if field == "sana" and val:
                val = timezone.localtime(val).replace(tzinfo=None)
            ws[f"{col}{row}"] = val
        row += 1

    response = HttpResponse(
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    wb.save(response)
    return response


# Asl modellarni ko'rinmas qilish (proxy ishlatamiz)
try:
    admin.site.unregister(Fizik_Korsatgichlar)
except Exception:
    pass

try:
    admin.site.unregister(Virtual_Korsatgichlar)
except Exception:
    pass


class DatchikKindFilter(admin.SimpleListFilter):
    title = _("Datchik turi")
    parameter_name = "kind"

    def lookups(self, request, model_admin):
        return (
            ("piezometr", _("Piezometr")),
            ("byef", _("Yuqori byef")),
            ("shelemer", _("Shelemer (SH)")),
            ("vodosliv", _("Vodosliv (V/S)")),
            ("atves", _("Atves (845-6)")),
            ("otves", _("Otves")),
            ("niveller", _("Niveller (O.D-)")),
        )

    def queryset(self, request, queryset):
        val = self.value()
        if not val:
            return queryset
        if val == "shelemer":
            return queryset.filter(nomi__iregex=r"^(sh\/|sh\.d\-)")
        if val == "vodosliv":
            return queryset.filter(nomi__istartswith="V/S")
        if val == "niveller":
            return queryset.filter(nomi__istartswith="O.D-")
        if val == "otves":
            return queryset.filter(nomi__icontains="otves")
        if val == "atves":
            return queryset.filter(nomi__regex=r"^\d+\-\d+")
        if val == "byef":
            return queryset.filter(nomi__icontains="byef")
        return queryset


class KorsatgichKindFilter(admin.SimpleListFilter):
    title = _("Log turi")
    parameter_name = "kind"

    def lookups(self, request, model_admin):
        return (
            ("piezometr", _("Piezometr")),
            ("byef", _("Yuqori byef")),
            ("shelemer", _("Shelemer (SH)")),
            ("vodosliv", _("Vodosliv (V/S)")),
            ("atves", _("Atves (845-6)")),
            ("otves", _("Otves")),
            ("niveller", _("Niveller (O.D-)")),
        )

    def queryset(self, request, queryset):
        val = self.value()
        if not val:
            return queryset
        if val == "shelemer":
            return queryset.filter(formula__datchik__nomi__iregex=r"^(sh\/|sh\.d\-)")
        if val == "vodosliv":
            return queryset.filter(formula__datchik__nomi__istartswith="V/S")
        if val == "niveller":
            return queryset.filter(formula__datchik__nomi__istartswith="O.D-")
        if val == "otves":
            return queryset.filter(formula__datchik__nomi__icontains="otves")
        if val == "atves":
            return queryset.filter(formula__datchik__nomi__regex=r"^\d+\-\d+")
        if val == "byef":
            return queryset.filter(formula__datchik__nomi__icontains="byef")
        return queryset


class JoylashuvInline(TranslationTabularInline):
    model = Joylashuv
    extra = 0


class SeksiyaInline(TranslationTabularInline):
    model = Seksiya
    extra = 0


class DatchikInline(TranslationTabularInline):
    model = Datchik
    extra = 0


class DataloggerChannelInline(admin.TabularInline):
    model = DataloggerChannel
    extra = 0
    show_change_link = True

class QurilmaJoylashuvInline(admin.TabularInline):
    model = QurilmaJoylashuv
    extra = 1
    autocomplete_fields = ("joylashuv",)

class JoylashuvQurilmaInline(admin.TabularInline):
    model = QurilmaJoylashuv
    extra = 1
    autocomplete_fields = ("qurilma",)

class QurilmaSeksiyaInline(admin.TabularInline):
    model = QurilmaSeksiya
    extra = 1
    autocomplete_fields = ("seksiya",)

class SeksiyaQurilmaInline(admin.TabularInline):
    model = QurilmaSeksiya
    extra = 1
    autocomplete_fields = ("qurilma",)

class KorsatgichInline(admin.TabularInline):
    model = Virtual_Korsatgichlar
    extra = 0
    fk_name = "formula"
    can_delete = False
    show_change_link = True
    readonly_fields = (
        "sana",
        "bosim_kpa", "bosim_mpa", "bosim_m",
        "suv_sathi", "suv_hajmi", "suv_sarfi", "loyqa", "temperatura",
        "deformatsiya_x", "deformatsiya_y", "deformatsiya_z", "vektor_ogish_korsatgichi",
        "temperatura_x", "temperatura_y", "temperatura_z",
        "sina", "sinb",
    )


class DatchikFormulaInline(admin.StackedInline):
    model = DatchikFormula
    extra = 1
    show_change_link = True
    fields = (
        "mezon_1", "mezon_2",
        "bosim_kpa", "bosim_mpa", "bosim_m",
        "suv_sathi", "suv_sarfi", "suv_hajmi",
        "temperatura", "loyqa",
        "deformatsiya_x", "deformatsiya_y", "deformatsiya_z",
        "temperatura_x", "temperatura_y", "temperatura_z",
        "sina", "sinb",
        "vektor_ogish_korsatgichi",
    )


@admin.register(Qurilmalar)
class QurilmalarAdmin(UnfoldTranslationAdmin):
    list_display = ("id", "nomi", "qurilmalar_haqida")
    search_fields = ("nomi",)
    inlines = [QurilmaJoylashuvInline, QurilmaSeksiyaInline]

@admin.register(Joylashuv)
class JoylashuvAdmin(UnfoldTranslationAdmin):
    list_display = ("id", "nomi")
    search_fields = ("nomi",)
    inlines = [JoylashuvQurilmaInline, SeksiyaInline, DatchikInline]

@admin.register(QurilmaJoylashuv)
class QurilmaJoylashuvAdmin(ModelAdmin):
    list_display = ("qurilma", "joylashuv")
    search_fields = ("qurilma__nomi", "joylashuv__nomi")
    autocomplete_fields = ("qurilma", "joylashuv")
    list_select_related = ("qurilma", "joylashuv")

@admin.register(Seksiya)
class SeksiyaAdmin(UnfoldTranslationAdmin):
    list_display = ("id", "nomi", "joylashuv")
    list_filter = ("joylashuv",)
    search_fields = ("nomi",)
    inlines = [SeksiyaQurilmaInline, DatchikInline]
    
@admin.register(QurilmaSeksiya)
class QurilmaSeksiyaAdmin(ModelAdmin):
    list_display = ("qurilma", "seksiya")
    search_fields = ("qurilma__nomi", "seksiya__nomi")
    autocomplete_fields = ("qurilma", "seksiya")
    list_select_related = ("qurilma", "seksiya")

@admin.register(Datchik)
class DatchikAdmin(UnfoldTranslationAdmin):
    list_display = ("id", "nomi", "qurilma", "joylashuv", "seksiya", "formula_status", "chart_link")
    list_filter = (DatchikKindFilter, "qurilma", "joylashuv", "seksiya")
    search_fields = ("nomi",)
    autocomplete_fields = ("qurilma", "joylashuv", "seksiya")
    list_select_related = ("qurilma", "joylashuv", "seksiya")
    inlines = [DataloggerChannelInline, DatchikFormulaInline]

    @admin.display(description="Formula", boolean=True)
    def formula_status(self, obj):
        return DatchikFormula.objects.filter(datchik=obj).exists()

    @admin.display(description=_("Grafik"))
    def chart_link(self, obj):
        url = reverse("admin:andijon_datchik_chart", args=[obj.id])
        return mark_safe(f'<a class="button" href="{url}">📈 Grafik</a>')

    def get_urls(self):
        urls = super().get_urls()
        custom = [
            path(
                "<int:datchik_id>/chart/",
                self.admin_site.admin_view(self.chart_view),
                name="andijon_datchik_chart",
            ),
        ]
        return custom + urls

    def chart_view(self, request, datchik_id: int):
        datchik = get_object_or_404(Datchik, pk=datchik_id)
        today = timezone.localdate()

        date_from = iso_date_default(request.GET.get("from"), today - datetime.timedelta(days=7))
        date_to = iso_date_default(request.GET.get("to"), today)

        chart_type = (request.GET.get("chart") or "line").strip().lower()
        period = (request.GET.get("period") or "raw").strip().lower()
        agg = (request.GET.get("agg") or "avg").strip().lower()

        if chart_type not in ("line", "bar"):
            chart_type = "line"
        if period not in ("raw", "day", "month"):
            period = "raw"
        if agg not in ("avg", "sum"):
            agg = "avg"

        tz = timezone.get_current_timezone()
        dt_from = timezone.make_aware(datetime.datetime.fromisoformat(date_from + " 00:00:00"), tz)
        dt_to = timezone.make_aware(datetime.datetime.fromisoformat(date_to + " 23:59:59"), tz)

        qs = (
            Virtual_Korsatgichlar.objects
            .filter(formula__datchik=datchik, sana__range=(dt_from, dt_to))
            .order_by("sana")
        )

        kind = detect_kind(datchik)

        # fields: (field_name, label, unit)
        if kind == "shelemer":
            fields = [
                ("deformatsiya_x", "Def X", "mm"),
                ("temperatura_x", "Temp X", "°C"),
                ("deformatsiya_y", "Def Y", "mm"),
                ("temperatura_y", "Temp Y", "°C"),
                ("deformatsiya_z", "Def Z", "mm"),
                ("temperatura_z", "Temp Z", "°C"),
            ]
            y_axis_title = "Qiymat (mm / °C)"
        elif kind == "vodosliv":
            fields = [
                ("suv_sarfi", "Suv sarfi", VALUE_TYPE_UNITS.get("suv_sarfi", "")),
                ("loyqa", "Loyqa", VALUE_TYPE_UNITS.get("loyqa", "")),
                ("suv_hajmi", "Suv hajmi", VALUE_TYPE_UNITS.get("suv_hajmi", "")),
            ]
            y_axis_title = "Qiymat"
        elif kind in ("otves", "atves"):
            fields = [
                ("deformatsiya_x", "Def X", "mm"),
                ("deformatsiya_y", "Def Y", "mm"),
                ("temperatura", "Temp", "°C"),
            ]
            y_axis_title = "Qiymat (mm / °C)"
        elif kind == "niveller":
            fields = [
                ("sina", "Sin(a)", ""),
                ("sinb", "Sin(b)", ""),
                ("temperatura", "Temp", "°C"),
            ]
            y_axis_title = "Qiymat"
        elif kind == "byef":
            fields = [
                ("deformatsiya_x", "Def X", "mm"),
                ("deformatsiya_y", "Def Y", "mm"),
                ("vektor_ogish_korsatgichi", "Vektor", "mm"),
            ]
            y_axis_title = "Qiymat (mm)"
        else:
            fields = [
                ("bosim_kpa", "Bosim", VALUE_TYPE_UNITS.get("bosim_kpa", "")),
                ("bosim_mpa", "Bosim", VALUE_TYPE_UNITS.get("bosim_mpa", "")),
                ("bosim_m", "Bosim", VALUE_TYPE_UNITS.get("bosim_m", "")),
                ("suv_sathi", "Suv sathi", VALUE_TYPE_UNITS.get("suv_sathi", "")),
                ("temperatura", "Temp", VALUE_TYPE_UNITS.get("temperatura", "")),
            ]
            y_axis_title = "Qiymat"

        # labelda birlik ko'rsatamiz
        def label_with_unit(human_label: str, unit: str) -> str:
            unit = (unit or "").strip()
            return f"{human_label} ({unit})" if unit else human_label

        labels = []
        datasets = []

        if period == "raw":
            series = {f[0]: [] for f in fields}
            for log in qs:
                labels.append(timezone.localtime(log.sana).strftime("%Y-%m-%d %H:%M"))
                for field, _lbl, _unit in fields:
                    series[field].append(getattr(log, field, None))
            datasets = [
                {"label": label_with_unit(lbl, unit), "data": series[field]}
                for field, lbl, unit in fields
            ]
        else:
            if period == "day":
                trunc = TruncDay("sana")
                label_fmt = "%Y-%m-%d"
            else:
                trunc = TruncMonth("sana")
                label_fmt = "%Y-%m"

            base = qs.annotate(t=trunc).values("t").distinct().order_by("t")
            label_map = [row["t"] for row in base]
            labels = [timezone.localtime(t).strftime(label_fmt) for t in label_map]

            for field, human_label, unit in fields:
                agg_expr = Sum(field) if agg == "sum" else Avg(field)
                rows = (
                    qs.annotate(t=trunc)
                      .values("t")
                      .annotate(v=agg_expr)
                      .order_by("t")
                )
                vmap = {r["t"]: (float(r["v"]) if r["v"] is not None else None) for r in rows}
                data = [vmap.get(t, None) for t in label_map]
                datasets.append({"label": label_with_unit(human_label, unit), "data": data})

        ctx = dict(
            self.admin_site.each_context(request),
            title=f"Grafik: {datchik.nomi}",
            datchik=datchik,
            date_from=date_from,
            date_to=date_to,
            chart_type=chart_type,
            period=period,
            agg=agg,
            labels_json=json.dumps(labels, ensure_ascii=False),
            datasets_json=json.dumps(datasets, ensure_ascii=False),
            # ✅ O'qlar nomi:
            x_axis_title="Sana / Vaqt",
            y_axis_title=y_axis_title,
        )
        return TemplateResponse(request, "admin/andijon/datchik_chart.html", ctx)


@admin.register(DatchikFormula)
class DatchikFormulaAdmin(ModelAdmin):
    list_display = ("id", "datchik", "mezon_1", "mezon_2", "qurilma", "joylashuv", "seksiya")
    list_filter = ("datchik__qurilma", "datchik__joylashuv", "datchik__seksiya")
    search_fields = ("datchik__nomi",)
    autocomplete_fields = ("datchik",)
    list_select_related = ("datchik", "datchik__qurilma", "datchik__joylashuv", "datchik__seksiya")
    inlines = [KorsatgichInline]

    @admin.display(description=_("Qurilma"))
    def qurilma(self, obj):
        return obj.datchik.qurilma if obj.datchik else "-"

    @admin.display(description=_("Joylashuv"))
    def joylashuv(self, obj):
        return obj.datchik.joylashuv if obj.datchik else "-"

    @admin.display(description=_("Seksiya"))
    def seksiya(self, obj):
        return obj.datchik.seksiya if obj.datchik else "-"


@admin.register(VirtualKorsatgich)
class VirtualKorsatgichAdmin(ModelAdmin):
    change_list_template = "admin/andijon/datchiklog/change_list_with_export.html"
    list_display = (
        "id", "datchik_nomi", "sana",
        "bosim_kpa_u", "bosim_mpa_u", "bosim_m_u",
        "suv_sathi_u", "suv_sarfi_u", "loyqa_u", "temperatura_u",
        "deformatsiya_x_u", "deformatsiya_y_u", "deformatsiya_z_u",
        "temperatura_x_u", "temperatura_y_u", "temperatura_z_u",
        "sina", "sinb", "vektor_ogish_korsatgichi_u",
        "suv_hajmi_u",
    )

    list_filter = (
        KorsatgichKindFilter,
        "sana",
        "formula__datchik__qurilma",
        "formula__datchik__joylashuv",
        "formula__datchik__seksiya",
    )
    search_fields = ("formula__datchik__nomi",)
    date_hierarchy = "sana"
    readonly_fields = ("sana",)
    list_select_related = (
        "formula", "formula__datchik",
        "formula__datchik__qurilma",
        "formula__datchik__joylashuv",
        "formula__datchik__seksiya",
    )
    ordering = ("-sana",)
    actions = []

    def get_urls(self):
        urls = super().get_urls()
        custom = [
            path(
                "export-excel/",
                self.admin_site.admin_view(self.export_excel_view),
                name="andijon_korsatgichlar_export_excel",
            ),
        ]
        return custom + urls

    def export_excel_view(self, request):
        cl = self.get_changelist_instance(request)
        qs = cl.get_queryset(request)
        template_path = os.path.join(
            settings.BASE_DIR,
            "andijon",
            "resources",
            "excel_templates",
            "export_template.xlsx",
        )
        return export_logs_to_excel_template(
            request=request,
            queryset=qs,
            template_path=template_path,
            filename="export_korsatgichlar.xlsx",
        )

    @admin.display(description=_("Datchik"))
    def datchik_nomi(self, obj):
        return obj.formula.datchik.nomi if obj.formula and obj.formula.datchik else "-"

    def _u(self, obj, field: str):
        v = getattr(obj, field, None)
        if v is None:
            return "—"
        unit = VALUE_TYPE_UNITS.get(field, "")
        return f"{v} {unit}" if unit else f"{v}"

    @admin.display(description="Bosim kPa")
    def bosim_kpa_u(self, obj): return self._u(obj, "bosim_kpa")

    @admin.display(description="Bosim MPa")
    def bosim_mpa_u(self, obj): return self._u(obj, "bosim_mpa")

    @admin.display(description="Bosim m")
    def bosim_m_u(self, obj): return self._u(obj, "bosim_m")

    @admin.display(description="Suv sathi")
    def suv_sathi_u(self, obj): return self._u(obj, "suv_sathi")

    @admin.display(description="Suv sarfi")
    def suv_sarfi_u(self, obj): return self._u(obj, "suv_sarfi")

    @admin.display(description="Loyqa")
    def loyqa_u(self, obj): return self._u(obj, "loyqa")

    @admin.display(description="Temp")
    def temperatura_u(self, obj): return self._u(obj, "temperatura")

    @admin.display(description="Def X")
    def deformatsiya_x_u(self, obj): return self._u(obj, "deformatsiya_x")

    @admin.display(description="Def Y")
    def deformatsiya_y_u(self, obj): return self._u(obj, "deformatsiya_y")

    @admin.display(description="Def Z")
    def deformatsiya_z_u(self, obj): return self._u(obj, "deformatsiya_z")

    @admin.display(description="Temp X")
    def temperatura_x_u(self, obj): return self._u(obj, "temperatura_x")

    @admin.display(description="Temp Y")
    def temperatura_y_u(self, obj): return self._u(obj, "temperatura_y")

    @admin.display(description="Temp Z")
    def temperatura_z_u(self, obj): return self._u(obj, "temperatura_z")

    @admin.display(description="Vektor")
    def vektor_ogish_korsatgichi_u(self, obj): return self._u(obj, "vektor_ogish_korsatgichi")

    @admin.display(description="Suv hajmi")
    def suv_hajmi_u(self, obj): return self._u(obj, "suv_hajmi")


@admin.register(FizikKorsatgich)
class FizikKorsatgichAdmin(ModelAdmin):
    list_display = ("id", "datchik", "ts", "value_type", "raw_value_u", "source_file", "created_at")
    list_filter = ("value_type", "ts", "datchik__qurilma", "datchik__joylashuv", "datchik__seksiya")
    search_fields = ("datchik__nomi", "source_file")
    autocomplete_fields = ("datchik",)
    date_hierarchy = "ts"
    ordering = ("-ts",)
    list_select_related = ("datchik", "datchik__qurilma", "datchik__joylashuv", "datchik__seksiya")

    @admin.display(description="Qiymat")
    def raw_value_u(self, obj):
        if obj.raw_value is None:
            return "—"
        unit = VALUE_TYPE_UNITS.get(obj.value_type, "")
        return f"{obj.raw_value} {unit}" if unit else f"{obj.raw_value}"


@admin.register(DataloggerChannel)
class DataloggerChannelAdmin(ModelAdmin):
    list_display = ("node_id", "channel", "value_type", "datchik", "qurilma", "joylashuv", "seksiya")
    list_filter = ("node_id", "channel", "value_type", "datchik__qurilma", "datchik__joylashuv", "datchik__seksiya")
    search_fields = ("node_id", "channel", "datchik__nomi")
    autocomplete_fields = ("datchik",)
    ordering = ("node_id", "channel")
    list_per_page = 50
    list_select_related = ("datchik", "datchik__qurilma", "datchik__joylashuv", "datchik__seksiya")

    @admin.display(description=_("Qurilma"))
    def qurilma(self, obj):
        return obj.datchik.qurilma if obj.datchik else "-"

    @admin.display(description=_("Joylashuv"))
    def joylashuv(self, obj):
        return obj.datchik.joylashuv if obj.datchik else "-"

    @admin.display(description=_("Seksiya"))
    def seksiya(self, obj):
        return obj.datchik.seksiya if obj.datchik else "-"


# =========================================================
# Weather
# =========================================================
class WeatherUploadForm(forms.Form):
    file = forms.FileField(label="Ob-havo fayli (JSON)")
    default_date = forms.DateField(label="Sana", required=False)


@admin.register(WeatherLog)
class WeatherLogAdmin(ModelAdmin):
    change_list_template = "admin/andijon/weatherlog/change_list_with_upload.html"
    list_display = ("ts", "harorat", "yomgir", "qor", "shamol", "namlik", "bosim")
    date_hierarchy = "ts"
    ordering = ("-ts",)

    @admin.display(description="🌡️ Havo harorati")
    def harorat(self, obj):
        return f"{getattr(obj, 'temperature_icon', '🌡️')} {obj.temperature} °C" if obj.temperature is not None else "—"

    @admin.display(description="🌧️ Yomg'ir sathi")
    def yomgir(self, obj):
        return f"{getattr(obj, 'rain_icon', '🌧️')} {obj.rain} mm" if obj.rain is not None else "—"

    @admin.display(description="🌨️ Qor sathi")
    def qor(self, obj):
        return f"{getattr(obj, 'snow_icon', '🌨️')} {obj.snow} mm" if obj.snow is not None else "—"

    @admin.display(description="💨 Shamol")
    def shamol(self, obj):
        if obj.wind_speed is None and obj.wind_direction is None:
            return "—"
        ws = f"{obj.wind_speed} m/s" if obj.wind_speed is not None else "-"
        wd = f"{obj.wind_direction}°" if obj.wind_direction is not None else "-"
        return f"{getattr(obj, 'wind_icon', '💨')} {ws} | {getattr(obj, 'wind_dir_icon', '🧭')} {wd}"

    @admin.display(description="💧 Havo namligi")
    def namlik(self, obj):
        return f"{getattr(obj, 'humidity_icon', '💧')} {obj.humidity} %" if obj.humidity is not None else "—"

    @admin.display(description="🧪 Atmosfera bosimi")
    def bosim(self, obj):
        return f"{getattr(obj, 'pressure_icon', '🧪')} {obj.pressure} hPa" if obj.pressure is not None else "—"

    def get_urls(self):
        urls = super().get_urls()
        custom = [
            path(
                "upload-weather/",
                self.admin_site.admin_view(self.upload_weather_view),
                name="andijon_weatherlog_upload",
            ),
        ]
        return custom + urls

    def upload_weather_view(self, request):
        if request.method == "POST":
            form = WeatherUploadForm(request.POST, request.FILES)
            if form.is_valid():
                f = form.cleaned_data["file"]
                default_date = form.cleaned_data.get("default_date")

                try:
                    data = json.loads(f.read().decode("utf-8"))
                except Exception:
                    messages.error(request, "JSON o'qilmadi. Fayl formati noto'g'ri.")
                    return TemplateResponse(request, "admin/andijon/weatherlog/upload.html", {"form": form})

                items = data if isinstance(data, list) else [data]

                created = 0
                for it in items:
                    ts_str = it.get("ts") or it.get("datetime") or it.get("time")
                    if ts_str:
                        try:
                            ts = datetime.datetime.fromisoformat(ts_str.replace("Z", "+00:00"))
                            if timezone.is_naive(ts):
                                ts = timezone.make_aware(ts, timezone.get_current_timezone())
                        except Exception:
                            ts = None
                    else:
                        ts = None

                    if ts is None:
                        if not default_date:
                            continue
                        ts = timezone.make_aware(
                            datetime.datetime.combine(default_date, datetime.time(0, 0)),
                            timezone.get_current_timezone(),
                        )

                    obj = WeatherLog(
                        ts=ts,
                        temperature=it.get("temperature"),
                        rain=it.get("rain"),
                        snow=it.get("snow"),
                        wind_speed=it.get("wind_speed"),
                        wind_direction=it.get("wind_direction"),
                        humidity=it.get("humidity"),
                        pressure=it.get("pressure"),
                    )
                    obj.save()
                    created += 1

                messages.success(request, f"{created} ta ob-havo log saqlandi ✅")
                return TemplateResponse(request, "admin/andijon/weatherlog/upload_done.html", {"created": created})

        else:
            form = WeatherUploadForm()

        return TemplateResponse(request, "admin/andijon/weatherlog/upload.html", {"form": form})


admin.site.site_header = "ANDIJON SUV OMBORI"
admin.site.site_title = "Admin panel"
admin.site.index_title = "Boshqaruv paneli"


# =========================
# ADMIN MENU ORDER (APP + MODEL)
# =========================

MODEL_ORDER = {
    "Qurilmalar": 1,
    "Joylashuv": 2,
    "Seksiya": 3,
    "Datchik": 4,
    "DataloggerChannel": 5,
    "DatchikFormula": 6,
    "WeatherLog": 7,
    "VirtualKorsatgich": 8,
    "FizikKorsatgich": 9,
}
APP_ORDER = {"andijon": 1}

_old_get_app_list = admin.site.get_app_list

def _sorted_app_list(request, app_label=None):
    app_list = _old_get_app_list(request, app_label)

    # 1) keraksiz app'larni yashirish
    app_list = [a for a in app_list if a["app_label"] not in HIDE_APPS]

    # 2) app'larni tartiblash
    def app_key(app):
        return (APP_ORDER.get(app["app_label"], 9999), app.get("name", ""))
    app_list.sort(key=app_key)

    # 3) har bir app ichida modellarni tartiblash
    for app in app_list:
        models = list(app.get("models", []))

        # (A) oldin barcha modellarni MODEL_ORDER bo'yicha sort qilamiz
        def model_key(m):
            # object_name — bu Model class nomi (masalan: "DatchikFormula")
            return (MODEL_ORDER.get(m.get("object_name"), 9999), m.get("name", ""))
        models.sort(key=model_key)

        # (B) siz xohlagan: FizikKorsatgich + VirtualKorsatgich ni pastga "Ko'rsatgichlar" bo'lib tushirish
        if app["app_label"] == "andijon":
            fizik = next((m for m in models if m.get("object_name") == "FizikKorsatgich"), None)
            virtual = next((m for m in models if m.get("object_name") == "VirtualKorsatgich"), None)

            models = [m for m in models if m.get("object_name") not in ("FizikKorsatgich", "VirtualKorsatgich")]

            header_row = {
                "name": "Ko'rsatgichlar",
                "header": "Ko'rsatgichlar",
                "object_name": "__HEADER_KORSATGICHLAR__",
                "admin_url": None,
                "add_url": None,
                "view_only": True,
            }

            block = [header_row]
            if virtual:
                block.append(virtual)
            if fizik:
                block.append(fizik)

            models = models + block

        app["models"] = models

    return app_list

admin.site.get_app_list = _sorted_app_list

