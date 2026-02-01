from modeltranslation.translator import register, TranslationOptions

from .models import (
    Qurilmalar,
    Joylashuv,
    Seksiya,
    Datchik,
)

@register(Qurilmalar)
class QurilmalarTO(TranslationOptions):
    fields = ("nomi",)

@register(Joylashuv)
class JoylashuvTO(TranslationOptions):
    fields = ("nomi",)

@register(Seksiya)
class SeksiyaTO(TranslationOptions):
    fields = ("nomi",)

@register(Datchik)
class DatchikTO(TranslationOptions):
    fields = ("nomi",)

