"""Formularz HTML do tworzenia i edycji kategorii (M2)."""

from typing import Any

from django import forms
from django.core.exceptions import ValidationError

from .models import Category
from .services import SLUG_MAX_LENGTH, validate_category_fields


class CategoryForm(forms.ModelForm):
    """Wspólny formularz dla dodawania i edycji kategorii.

    Pole slug jest zdefiniowane jako zwykły CharField, ponieważ domyślny SlugField
    odrzuca spacje i polskie znaki przed normalizacją adresu w services.py.
    """

    slug = forms.CharField(
        label="Adres",
        max_length=SLUG_MAX_LENGTH,
        required=False,
        widget=forms.TextInput(attrs={"class": "input"}),
    )

    class Meta:
        model = Category
        fields = ("name", "slug", "description")
        labels = {"name": "Nazwa", "description": "Opis"}
        # Klasy CSS "input" i "textarea" pochodzą ze wspólnego arkusza static/css/base.css.
        widgets = {
            "name": forms.TextInput(attrs={"class": "input"}),
            "description": forms.Textarea(attrs={"class": "textarea", "rows": 4}),
        }

    def clean(self) -> dict[str, Any]:
        """Przekazuje dane formularza do wspólnej walidacji w services.py bez powielania reguł."""
        cleaned = super().clean()
        if "name" not in cleaned or "slug" not in cleaned:
            return cleaned
        try:
            cleaned["name"], cleaned["slug"] = validate_category_fields(
                cleaned["name"], cleaned["slug"], exclude_id=self.instance.pk
            )
        except ValidationError as error:
            # Przypisanie komunikatów błędów bezpośrednio do odpowiednich pól formularza (name lub slug).
            self.add_error(None, error)
        return cleaned
