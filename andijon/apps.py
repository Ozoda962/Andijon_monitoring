from django.apps import AppConfig

class AndijonConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "andijon"
    verbose_name = ("Datchiklar konfiguratsiyasi")

    def ready(self):
        import andijon.translation
