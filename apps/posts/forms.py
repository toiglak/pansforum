"""Formularz dodawania i edycji posta (M3)."""

from django import forms

from apps.categories.models import Category

from .services import TITLE_MAX_LENGTH


class PostForm(forms.Form):
    """Prosty formularz posta — korzysta z tych samych klas CSS co M1."""

    category = forms.ModelChoiceField(
        queryset=Category.objects.all(),
        label="Kategoria",
        empty_label="Wybierz kategorię",
    )
    title = forms.CharField(
        label="Tytuł",
        max_length=TITLE_MAX_LENGTH,
    )
    body = forms.CharField(
        label="Treść",
        widget=forms.Textarea,
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Ustawiamy klasy ze wspólnego base.css
        for field in self.fields.values():
            if isinstance(field.widget, forms.Textarea):
                field.widget.attrs["class"] = "textarea"
            else:
                field.widget.attrs["class"] = "input"
        self.fields["title"].widget.attrs["placeholder"] = "Tytuł posta"
        self.fields["body"].widget.attrs["placeholder"] = "Napisz treść posta…"
