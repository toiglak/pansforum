from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods, require_GET, require_POST

from apps.accounts.services import DjangoAccessChecker

from .forms import ReportForm
from .services import ModerationService


class ContentIntegrationUnavailable(Exception):
    """Informuje o braku integracji z modułami M3 i M4."""


class NiepodlaczoneUslugiTresci:
    """Tymczasowy punkt integracji z modułami postów i komentarzy."""

    def get_target(self, kind, id):
        raise ContentIntegrationUnavailable(
            "Moduł treści nie został jeszcze podłączony."
        )

    def hide_content(self, kind, id):
        raise ContentIntegrationUnavailable(
            "Moduł ukrywania treści nie został jeszcze podłączony."
        )


def get_service():
    """Przygotowuje serwis moderacji wraz z jego zależnościami."""

    # Korzystamy z systemu uprawnień modułu M1.
    access = DjangoAccessChecker()

    # Po integracji M3 i M4 podłączymy ich właściwe usługi.
    tresci = NiepodlaczoneUslugiTresci()

    return ModerationService(
        access=access,
        lookup=tresci,
        moderation=tresci,
    )


@login_required
@require_http_methods(["GET", "POST"])
def submit_report(request, target_type, target_id):
    """Wyświetla formularz i obsługuje wysyłanie zgłoszenia."""

    service = get_service()

    # Sprawdzamy uprawnienia zalogowanego użytkownika.
    if not service.access.has_role(request.user.id, "user"):
        raise PermissionDenied(
            "Nie masz uprawnień do zgłaszania treści."
        )

    # Sprawdzamy poprawność celu zgłoszenia.
    if target_type not in ("post", "comment") or target_id <= 0:
        raise Http404("Nieprawidłowy cel zgłoszenia.")

    status = 200

    if request.method == "POST":

        # Pobieramy dane przesłane przez użytkownika.
        form = ReportForm(request.POST)

        if form.is_valid():
            try:
                service.submit_report(
                    reporter_id=request.user.id,
                    kind=target_type,
                    target_id=target_id,
                    reason=form.cleaned_data["reason"],
                )

            except ValidationError as blad:
                form.add_error(None, blad)

            except ContentIntegrationUnavailable as blad:
                form.add_error(None, str(blad))
                status = 503

            else:
                messages.success(
                    request, "Zgłoszenie zostało wysłane."
                )
                return redirect("/")

    else:
        # Wyświetlamy pusty formularz.
        form = ReportForm()

    return render(
        request,
        "moderation/report_form.html",
        {"form": form, "return_url": "/"},
        status=status,
    )


@login_required
@require_GET
def report_queue(request):
    """Wyświetla kolejkę zgłoszeń lub historię moderacji."""

    service = get_service()

    # Sprawdzamy, którą zakładkę wybrał moderator.
    zakladka = request.GET.get("tab", "pending")

    if zakladka == "history":

        # Pobieramy rozpatrzone zgłoszenia.
        zgloszenia = service.get_reviewed_reports(
            request.user.id
        )

    else:

        # Domyślnie wyświetlamy oczekujące zgłoszenia.
        zakladka = "pending"

        zgloszenia = service.get_pending_reports(
            request.user.id
        )

    # Pobieramy również dane powiązane ze zgłoszeniami.
    zgloszenia = zgloszenia.select_related(
        "reporter",
        "post",
        "comment",
        "reviewed_by",
    )

    # Przekazujemy zgłoszenia i aktywną zakładkę do szablonu.
    return render(
        request,
        "moderation/report_queue.html",
        {
            "reports": zgloszenia,
            "active_tab": zakladka,
        },
    )


@login_required
@require_POST
def review_report(request, report_id):
    """Obsługuje decyzję moderatora dotyczącą zgłoszenia."""

    service = get_service()

    # Pobieramy decyzję z formularza.
    decyzja = request.POST.get("decision", "")

    try:
        service.review_report(
            moderator_id=request.user.id,
            report_id=report_id,
            decision=decyzja,
        )

    except ValidationError as blad:
        messages.error(request, "; ".join(blad.messages))

    except ContentIntegrationUnavailable as blad:
        messages.error(request, str(blad))

    else:
        messages.success(
            request, "Zgłoszenie zostało rozpatrzone."
        )

    # Po podjęciu decyzji wracamy do kolejki oczekujących.
    return redirect("moderation:report_queue")
