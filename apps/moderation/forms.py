from django import forms


class ReportForm(forms.Form):
    """Formularz zgłaszania posta lub komentarza."""

    # Pole tekstowe, w którym użytkownik podaje powód zgłoszenia.
    reason = forms.CharField(
        label="Powód zgłoszenia",
        required=True,
        strip=True,
        widget=forms.Textarea(
            attrs={
                "class": "textarea",
                "rows": 4,
                "placeholder": "Opisz powód zgłoszenia...",
            }
        ),
        error_messages={
            "required": "Podaj powód zgłoszenia.",
        },
    )
