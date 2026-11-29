from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from core.contracts import (
    AccessChecker,
    ContentLookup,
    ContentModeration,
    ContentKind,
)

from .models import Report


class ModerationService:
    """Klasa odpowiedzialna za obsługę zgłoszeń i moderację treści."""

    def __init__(
        self,
        access: AccessChecker,
        lookup: ContentLookup,
        moderation: ContentModeration,
    ):
        # Sprawdzanie uprawnień użytkowników.
        self.access = access

        # Wyszukiwanie postów i komentarzy.
        self.lookup = lookup

        # Ukrywanie treści naruszających regulamin.
        self.moderation = moderation

    def submit_report(
        self,
        reporter_id: int | None,
        kind: ContentKind,
        target_id: int,
        reason: str,
    ) -> Report:
        """Tworzy nowe zgłoszenie posta lub komentarza."""

        # Sprawdzamy uprawnienia osoby zgłaszającej.
        if not self.access.has_role(reporter_id, "user"):
            raise PermissionDenied(
                "Nie masz uprawnień do zgłaszania treści."
            )

        # Sprawdzamy poprawność celu zgłoszenia.
        if kind not in ("post", "comment") or target_id <= 0:
            raise ValidationError(
                "Nieprawidłowy cel zgłoszenia."
            )

        # Sprawdzamy, czy zgłaszana treść istnieje.
        tresc = self.lookup.get_target(kind, target_id)

        if tresc is None or tresc.hidden:
            raise ValidationError(
                "Zgłaszana treść jest niedostępna."
            )

        # Usuwamy zbędne spacje z powodu zgłoszenia.
        powod = reason.strip()

        # Nie pozwalamy wysłać pustego zgłoszenia.
        if not powod:
            raise ValidationError(
                "Podaj powód zgłoszenia."
            )

        # Zapisujemy nowe zgłoszenie w bazie danych.
        return Report.objects.create(
            reporter_id=reporter_id,
            post_id=target_id if kind == "post" else None,
            comment_id=target_id if kind == "comment" else None,
            reason=powod,
            status=Report.Status.PENDING,
        )

    def get_pending_reports(self, moderator_id: int | None):
        """Zwraca listę oczekujących zgłoszeń."""

        # Sprawdzamy uprawnienia moderatora.
        if not self.access.has_role(moderator_id, "moderator"):
            raise PermissionDenied(
                "Nie masz uprawnień do przeglądania zgłoszeń."
            )

        # Najstarsze zgłoszenia wyświetlamy jako pierwsze.
        return Report.objects.filter(
            status=Report.Status.PENDING
        ).order_by("created_at", "id")

    def get_reviewed_reports(self, moderator_id: int | None):
        """Zwraca historię rozpatrzonych zgłoszeń."""

        # Historia jest dostępna tylko dla uprawnionych osób.
        if not self.access.has_role(moderator_id, "moderator"):
            raise PermissionDenied(
                "Nie masz uprawnień do przeglądania historii."
            )

        # Pobieramy zgłoszenia odrzucone oraz zakończone
        # ukryciem treści.
        return Report.objects.filter(
            status__in=[
                Report.Status.DISMISSED,
                Report.Status.RESOLVED,
            ]
        ).order_by("-reviewed_at", "-id")

    @transaction.atomic
    def review_report(
        self,
        moderator_id: int | None,
        report_id: int,
        decision: str,
    ) -> Report:
        """Rozpatruje zgłoszenie przez moderatora."""

        # Sprawdzamy uprawnienia osoby rozpatrującej.
        if not self.access.has_role(moderator_id, "moderator"):
            raise PermissionDenied(
                "Nie masz uprawnień do rozpatrywania zgłoszeń."
            )

        # Sprawdzamy, czy decyzja jest prawidłowa.
        if decision not in (
            Report.Status.DISMISSED,
            Report.Status.RESOLVED,
        ):
            raise ValidationError(
                "Nieprawidłowa decyzja moderatora."
            )

        # Blokujemy rekord na czas transakcji.
        # Zapobiega to jednoczesnemu rozpatrzeniu
        # tego samego zgłoszenia przez dwóch moderatorów.
        try:
            zgloszenie = Report.objects.select_for_update().get(
                pk=report_id
            )
        except Report.DoesNotExist:
            raise ValidationError(
                "Zgłoszenie nie istnieje."
            )

        # Nie można ponownie rozpatrzyć zakończonego zgłoszenia.
        if zgloszenie.status != Report.Status.PENDING:
            raise ValidationError(
                "To zgłoszenie zostało już rozpatrzone."
            )

        # Jeśli moderator chce ukryć treść,
        # ustalamy jej rodzaj i identyfikator.
        if decision == Report.Status.RESOLVED:
            if zgloszenie.post_id is not None:
                rodzaj = "post"
                identyfikator = zgloszenie.post_id
            else:
                rodzaj = "comment"
                identyfikator = zgloszenie.comment_id

            # Sprawdzamy, czy zgłoszona treść nadal istnieje.
            tresc = self.lookup.get_target(
                rodzaj, identyfikator
            )

            if tresc is None:
                raise ValidationError(
                    "Zgłoszona treść nie istnieje."
                )

            # Ukrywamy treść tylko wtedy, gdy jest widoczna.
            if not tresc.hidden:
                powodzenie = self.moderation.hide_content(
                    rodzaj, identyfikator
                )

                # Nie zmieniamy statusu, jeśli ukrycie
                # treści się nie powiedzie.
                if not powodzenie:
                    raise ValidationError(
                        "Nie udało się ukryć zgłoszonej treści."
                    )

        # Zapisujemy decyzję moderatora.
        zgloszenie.status = decision

        # Zapisujemy informację o moderatorze.
        zgloszenie.reviewed_by_id = moderator_id

        # Zapisujemy datę i godzinę rozpatrzenia.
        zgloszenie.reviewed_at = timezone.now()

        # Aktualizujemy zgłoszenie w bazie danych.
        zgloszenie.save(
            update_fields=[
                "status",
                "reviewed_by",
                "reviewed_at",
            ]
        )

        return zgloszenie
