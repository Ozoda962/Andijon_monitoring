from django.db import models
from django.utils.translation import gettext_lazy as _
from django.core.exceptions import ValidationError

VALUE_TYPE_UNITS = {
    "bosim_kpa": "kPa",
    "bosim_mpa": "MPa",
    "bosim_m": "m",
    "temperatura": "°C",
    "temperatura_x": "°C",
    "temperatura_y": "°C",
    "temperatura_z": "°C",
    "suv_sathi": "m",
    "suv_sarfi": "l/sek",
    "loyqa": "NTU",
    "deformatsiya_x": "mm",
    "deformatsiya_y": "mm",
    "deformatsiya_z": "mm",
    "vektor_ogish_korsatgichi": "mm",
    "sina": "",
    "sinb": "",
    "suv_hajmi": "mln.m³",
}


class WeatherLog(models.Model):
    ts = models.DateTimeField(_("Vaqti"))

    temperature = models.FloatField(_("Havo harorati (°C)"), null=True, blank=True)
    temperature_icon = models.CharField(default="🌡️", max_length=5)

    rain = models.FloatField(_("Yomg'ir sathi (mm)"), null=True, blank=True)
    rain_icon = models.CharField(default="🌧️", max_length=5)

    snow = models.FloatField(_("Qor sathi (mm)"), null=True, blank=True)
    snow_icon = models.CharField(default="🌨️", max_length=5)

    wind_speed = models.FloatField(_("Shamol tezligi (m/s)"), null=True, blank=True)
    wind_direction = models.IntegerField(_("Shamol yo'nalishi (°)"), null=True, blank=True)
    wind_icon = models.CharField(default="💨", max_length=5)
    wind_dir_icon = models.CharField(default="🧭", max_length=5)

    humidity = models.FloatField(_("Havo namligi (%)"), null=True, blank=True)
    humidity_icon = models.CharField(default="💧", max_length=5)

    pressure = models.FloatField(_("Atmosfera bosimi (hPa)"), null=True, blank=True)
    pressure_icon = models.CharField(default="🧪", max_length=5)

    class Meta:
        verbose_name = _("Ob-havo logi")
        verbose_name_plural = _("Ob-havo loglari")

    def __str__(self):
        return f"Ob-havo — {self.ts:%Y-%m-%d %H:%M}"
    
class Joylashuv(models.Model):
    nomi = models.CharField(max_length=255, blank=True, null=True)

    class Meta:
        verbose_name = _("Joylashuv")
        verbose_name_plural = _("Joylashuvlar")

    def __str__(self):
        return self.nomi or f"Joylashuv #{self.id}"

class Seksiya(models.Model):
    nomi = models.CharField(max_length=255)

    joylashuv = models.ForeignKey(
        Joylashuv,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="joylashuv_seksiyalar",
    )

    class Meta:
        verbose_name = _("Seksiya")
        verbose_name_plural = _("Seksiyalar")

    def __str__(self):
        return self.nomi


class Qurilmalar(models.Model):
    nomi = models.CharField(max_length=255)
    qurilmalar_haqida = models.FileField(upload_to="qurilma_docs/",null=True,blank=True)
    
    joylashuvlar = models.ManyToManyField(
        "Joylashuv",
        through="QurilmaJoylashuv",
        related_name="qurilmalar",
        blank=True,
    )

    seksiyalar = models.ManyToManyField(
        Seksiya,
        through="QurilmaSeksiya",
        related_name="qurilmalar",
        blank=True,
    )

    class Meta:
        verbose_name = _("Qurilma")
        verbose_name_plural = _("Qurilmalar")

    def __str__(self):
        return self.nomi 


  
class QurilmaJoylashuv(models.Model):
    qurilma = models.ForeignKey(
        Qurilmalar, 
        on_delete=models.CASCADE, 
        related_name="qurilma_joylashuvlar_set"
    )

    joylashuv = models.ForeignKey(
        Joylashuv, 
        on_delete=models.CASCADE, 
        related_name="joylashuv_qurilmalar_set"
    )

    class Meta:
        unique_together = ("qurilma", "joylashuv")
        verbose_name = "Qurilma-joylashuvi"
        verbose_name_plural = "Qurilma-Joylashuvlari"

    def __str__(self):
        return f"{self.qurilma.nomi} - {self.joylashuv.nomi}"

class QurilmaSeksiya(models.Model):
    qurilma = models.ForeignKey(
        Qurilmalar,
        on_delete=models.CASCADE,
        related_name="qurilma_seksiyalar",
    )
    seksiya = models.ForeignKey(
        Seksiya,
        on_delete=models.CASCADE,
        related_name="seksiya_qurilmalar",
    )

    class Meta:
        unique_together = ("qurilma", "seksiya")

    def __str__(self):
        return f"{self.qurilma.nomi}-{self.seksiya.nomi}"

class Datchik(models.Model):
    nomi = models.CharField(max_length=255, unique=True)

    qurilma = models.ForeignKey(
        Qurilmalar,
        on_delete=models.CASCADE,
        related_name="qurilma_datchiklar",
    )

    joylashuv = models.ForeignKey(
        Joylashuv,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="joylashuv_datchiklar",
    )

    seksiya = models.ForeignKey(
        Seksiya,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="seksiya_datchiklar",
    )

    A = models.FloatField(null=True, blank=True)
    B = models.FloatField(null=True, blank=True)
    C = models.FloatField(null=True, blank=True)
    D = models.FloatField(null=True, blank=True)

    def clean(self):
        if self.qurilma_id and self.joylashuv_id:
            ok = QurilmaJoylashuv.objects.filter(
                qurilma_id=self.qurilma_id,
                joylashuv_id=self.joylashuv_id
            ).exists()
            if not ok:
                raise ValidationError({
                    "joylashuv": "Bu joylashuv tanlangan qurilmaga biriktirilmagan."
                })

        if self.qurilma_id and self.seksiya_id:
            ok = QurilmaSeksiya.objects.filter(
                qurilma_id=self.qurilma_id,
                seksiya_id=self.seksiya_id
            ).exists()
            if not ok:
                raise ValidationError({
                    "seksiya": "Bu seksiya tanlangan qurilmaga biriktirilmagan."
                })

        if self.seksiya_id and self.joylashuv_id:
            if self.seksiya.joylashuv_id and self.seksiya.joylashuv_id != self.joylashuv_id:
                raise ValidationError({
                    "seksiya": "Tanlangan seksiya boshqa joylashuvga tegishli."
                })

    def save(self, *args, **kwargs):
        self.full_clean() 
        return super().save(*args, **kwargs)

    class Meta:
        verbose_name = _("Datchik")
        verbose_name_plural = _("Datchiklar")

    def __str__(self):
        return self.nomi


class DatchikFormula(models.Model):
    datchik = models.ForeignKey(
        Datchik,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="formulas",
    )

    mezon_1 = models.FloatField(null=True, blank=True)
    mezon_2 = models.FloatField(null=True, blank=True)

    bosim_kpa = models.CharField(max_length=255, null=True, blank=True)    
    bosim_mpa = models.CharField(max_length=255, null=True, blank=True)
    bosim_m = models.CharField(max_length=255, null=True, blank=True)
    
    suv_sathi = models.CharField(max_length=255, null=True, blank=True)
    suv_hajmi = models.CharField(max_length=255, null=True, blank=True)
    
    temperatura = models.CharField(max_length=255, null=True, blank=True)
    suv_sarfi = models.CharField(max_length=255, null=True, blank=True)
    loyqa = models.CharField(max_length=255, null=True, blank=True)

    deformatsiya_x = models.CharField(max_length=255, null=True, blank=True)
    deformatsiya_y = models.CharField(max_length=255, null=True, blank=True)
    deformatsiya_z = models.CharField(max_length=255, null=True, blank=True)
    vektor_ogish_korsatgichi = models.CharField(max_length=255, null=True, blank=True)

    temperatura_x = models.CharField(max_length=255, null=True, blank=True)
    temperatura_y = models.CharField(max_length=255, null=True, blank=True)
    temperatura_z = models.CharField(max_length=255, null=True, blank=True)

    sina = models.CharField(max_length=255, null=True, blank=True)
    sinb = models.CharField(max_length=255, null=True, blank=True)

    class Meta:
        verbose_name = _("Formula")
        verbose_name_plural = _("Formulalar")

    def __str__(self):
        if self.datchik:
            return f"Formula: {self.datchik.nomi}"
        return f"Formula #{self.id}"


class Virtual_Korsatgichlar(models.Model):
    sana = models.DateTimeField(db_index=True)

    formula = models.ForeignKey(
        DatchikFormula,
        on_delete=models.SET_NULL,
        related_name="korsatgichlar",
        null=True,
        blank=True,
    )

    bosim_kpa = models.FloatField(null=True, blank=True)
    bosim_mpa = models.FloatField(null=True, blank=True)
    bosim_m = models.FloatField(null=True, blank=True)

    suv_sathi = models.FloatField(null=True, blank=True)
    suv_hajmi = models.FloatField(null=True, blank=True)

    temperatura = models.FloatField(null=True, blank=True)
    suv_sarfi = models.FloatField(null=True, blank=True)
    loyqa = models.FloatField(null=True, blank=True)

    deformatsiya_x = models.FloatField(null=True, blank=True)
    deformatsiya_y = models.FloatField(null=True, blank=True)
    deformatsiya_z = models.FloatField(null=True, blank=True)
    vektor_ogish_korsatgichi = models.FloatField(null=True, blank=True)

    temperatura_x = models.FloatField(null=True, blank=True)
    temperatura_y = models.FloatField(null=True, blank=True)
    temperatura_z = models.FloatField(null=True, blank=True)

    sina = models.FloatField(null=True, blank=True)
    sinb = models.FloatField(null=True, blank=True)

    class Meta:
        verbose_name = _("Virtual Ko'rsatkich")
        verbose_name_plural = _("Virtual Ko'rsatkichlar")
        constraints = [
            models.UniqueConstraint(fields=["formula", "sana"], name="uniq_log_formula_sana")
        ]

    def __str__(self):
        if self.formula and self.formula.datchik:
            return f"{self.formula.datchik.nomi} @ {self.sana}"
        return f"Datchik_Korsatgichlar #{self.id}"


class DataloggerChannel(models.Model):
    node_id = models.CharField(max_length=50)  # 114724, 107474, 122441
    channel = models.CharField(max_length=10)  # ch1, ch2, temp, ch1_bosim, ch1_temp

    datchik = models.ForeignKey(
        Datchik,
        on_delete=models.CASCADE,
        related_name="channels",
    )

    VALUE_TYPES = [
        ("bosim_kpa", _("Bosim (kPa)")),
        ("bosim_mpa", _("Bosim (MPa)")),
        ("bosim_m", _("Bosim (m)")),
        ("suv_sathi", _("Suv sathi")),
        ("suv_hajmi", _("Suv hajmi")),
        ("deformatsiya_x", _("Deformatsiya X")),
        ("deformatsiya_y", _("Deformatsiya Y")),
        ("deformatsiya_z", _("Deformatsiya Z")),
        ("vektor_ogish_korsatgichi", _("Vektor Og'ish")),
        ("temperatura", _("Temperatura")),
        ("temperatura_x", _("Temperatura X")),
        ("temperatura_y", _("Temperatura Y")),
        ("temperatura_z", _("Temperatura Z")),
        ("suv_sarfi", _("Suv sarfi")),
        ("loyqa", _("Loyqa")),
        ("sina", _("Sin(A)")),
        ("sinb", _("Sin(B)")),        
    ]
    value_type = models.CharField(max_length=50, choices=VALUE_TYPES)
    
    class Meta:
        verbose_name = _("Datalogger kanali")
        verbose_name_plural = _("Datalogger kanallari")
        constraints = [
            models.UniqueConstraint(fields=["node_id", "channel", "value_type"], name="uniq_node_channel_type")
        ]

    def save(self, *args, **kwargs):
        if self.channel:
            self.channel = self.channel.strip().lower()
        if self.node_id:
            self.node_id = self.node_id.strip()
        if self.value_type:
            self.value_type = self.value_type.strip().lower()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.node_id} {self.channel} → {self.datchik.nomi} [{self.value_type}]"


class Fizik_Korsatgichlar(models.Model):
    VALUE_TYPES = [
        ("bosim_kpa", _("Bosim (kPa)")),
        ("bosim_mpa", _("Bosim (MPa)")),
        ("bosim_m", _("Bosim (m)")),
        ("deformatsiya_x", _("Deformatsiya X")),
        ("deformatsiya_y", _("Deformatsiya Y")),
        ("deformatsiya_z", _("Deformatsiya Z")),
        ("sina", _("Sin(A)")),
        ("sinb", _("Sin(B)")),
        ("vektor_ogish_korsatgichi", _("Vektor Og'ish")),
        ("temperatura", _("Temperatura")),
        ("temperatura_x", _("Temperatura X")),
        ("temperatura_y", _("Temperatura Y")),
        ("temperatura_z", _("Temperatura Z")),
        ("loyqa", _("Loyqa")),
        ("suv_sathi", _("Suv sathi")),
        ("suv_sarfi", _("Suv sarfi")),
        ("suv_hajmi", _("Suv hajmi")),
    ]

    datchik = models.ForeignKey(Datchik, on_delete=models.CASCADE, related_name="raw_readings")
    ts = models.DateTimeField(db_index=True)
    value_type = models.CharField(max_length=50, db_index=True, choices=VALUE_TYPES)
    raw_value = models.FloatField(null=True, blank=True)

    source_file = models.CharField(max_length=500, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)    

    def save(self, *args, **kwargs):
        if self.value_type:
            self.value_type = self.value_type.strip().lower()
        super().save(*args, **kwargs)

    class Meta:
        verbose_name = _("Fizik ko'rsatgich")
        verbose_name_plural = _("Fizik ko'rsatgichlar")
        constraints = [
            models.UniqueConstraint(fields=["datchik", "ts", "value_type"], name="uniq_raw_datchik_ts_type")
        ]
        indexes = [
            models.Index(fields=["datchik", "ts"]),
            models.Index(fields=["value_type", "ts"]),
        ]

    @property
    def birlik(self):
        return VALUE_TYPE_UNITS.get(self.value_type, "")

    def __str__(self):
        return f"{self.datchik.nomi} {self.value_type} @ {self.ts}"


class DatchikState(models.Model):
    datchik = models.OneToOneField(
        Datchik,
        on_delete=models.CASCADE,
        related_name="state",
    )
    last_log_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = _("Datchik holati")
        verbose_name_plural = _("Datchik holatlari")

    def __str__(self):
        return f"State: {self.datchik.nomi}"

class FizikKorsatgich(Fizik_Korsatgichlar):
    class Meta:
        proxy = True
        verbose_name = _("Fizik ko'rsatkich")
        verbose_name_plural = _("Fizik ko'rsatkichlar")


class VirtualKorsatgich(Virtual_Korsatgichlar):
    class Meta:
        proxy = True
        verbose_name = _("Virtual ko'rsatkich")
        verbose_name_plural = _("Virtual ko'rsatkichlar")