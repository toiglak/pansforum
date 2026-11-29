from unittest.mock import patch

from django.test import TestCase
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied, ValidationError

from apps.categories.models import Category
from apps.posts.models import Post
from apps.comments.models import Comment
from apps.moderation.models import Report
from apps.moderation.services import ModerationService

from core.contracts import ContentRef

from .fakes import (
    FakeContentLookup,
    FakeAccessChecker,
    FakeContentModeration,
)


class TestModerationService(TestCase):
    """Testy logiki zgłoszeń i moderacji w module M6."""

    def setUp(self):
        # Przygotowujemy trzy atrapy.
        self.lookup = FakeContentLookup()
        self.access = FakeAccessChecker()
        self.moderation = FakeContentModeration(self.lookup)

        # Przekazujemy atrapy do naszego serwisu.
        self.service = ModerationService(
            self.access,
            self.lookup,
            self.moderation,
        )

        # Tworzymy przykładowych użytkowników.
        User = get_user_model()

        self.student = User.objects.create_user(username="student")
        self.autor = User.objects.create_user(username="autor")
        self.moderator = User.objects.create_user(username="moderator")

        # Nadajemy użytkownikom role w atrapie.
        self.access.add_user(self.student.id, "user")
        self.access.add_user(self.autor.id, "user")
        self.access.add_user(self.moderator.id, "moderator")

        # Tworzymy kategorię w bazie testowej.
        self.kategoria = Category.objects.create(
            name="Ogłoszenia",
            slug="ogloszenia",
        )

        # Tworzymy przykładowy post.
        self.post = Post.objects.create(
            author=self.autor,
            category=self.kategoria,
            title="Przykładowy post",
            body="Przykładowa treść posta.",
        )

        # Tworzymy przykładowy komentarz.
        self.komentarz = Comment.objects.create(
            post=self.post,
            author=self.autor,
            body="Przykładowy komentarz.",
        )

        # Dodajemy informacje o treściach do atrapy.
        self.lookup.add_target(
            ContentRef(
                kind="post",
                id=self.post.id,
                author_id=self.autor.id,
            )
        )

        self.lookup.add_target(
            ContentRef(
                kind="comment",
                id=self.komentarz.id,
                author_id=self.autor.id,
            )
        )

    def utworz_zgloszenie(self):
        """Metoda pomocnicza tworząca zgłoszenie posta."""

        return self.service.submit_report(
            self.student.id,
            "post",
            self.post.id,
            "Spam",
        )

    # ==========================================
    # TESTY TWORZENIA ZGŁOSZEŃ
    # ==========================================

    def test_zgloszenie_posta(self):
        zgloszenie = self.utworz_zgloszenie()

        self.assertEqual(zgloszenie.post_id, self.post.id)
        self.assertEqual(zgloszenie.reporter_id, self.student.id)
        self.assertEqual(zgloszenie.reason, "Spam")
        self.assertEqual(zgloszenie.status, Report.Status.PENDING)
        self.assertIsNone(zgloszenie.comment_id)
        self.assertEqual(Report.objects.count(), 1)

    def test_zgloszenie_komentarza(self):
        zgloszenie = self.service.submit_report(
            self.student.id,
            "comment",
            self.komentarz.id,
            "Obraźliwa treść",
        )

        self.assertEqual(
            zgloszenie.comment_id, self.komentarz.id
        )
        self.assertIsNone(zgloszenie.post_id)
        self.assertEqual(zgloszenie.status, Report.Status.PENDING)
        self.assertEqual(Report.objects.count(), 1)

    def test_zgloszenie_przez_goscia(self):
        # Gość nie może zgłaszać treści.
        with self.assertRaises(PermissionDenied):
            self.service.submit_report(
                None, "post", self.post.id, "Spam"
            )

        self.assertEqual(Report.objects.count(), 0)

    def test_zgloszenie_nieistniejacej_tresci(self):
        with self.assertRaises(ValidationError):
            self.service.submit_report(
                self.student.id, "post", 999, "Spam"
            )

        self.assertEqual(Report.objects.count(), 0)

    def test_zgloszenie_ukrytej_tresci(self):
        # Ukrywamy post w atrapie.
        self.moderation.hide_content("post", self.post.id)

        with self.assertRaises(ValidationError):
            self.utworz_zgloszenie()

        self.assertEqual(Report.objects.count(), 0)

    def test_zgloszenie_bez_powodu(self):
        with self.assertRaises(ValidationError):
            self.service.submit_report(
                self.student.id, "post", self.post.id, "   "
            )

        self.assertEqual(Report.objects.count(), 0)

    def test_nieprawidlowy_cel_zgloszenia(self):
        # Nieprawidłowy rodzaj treści.
        with self.assertRaises(ValidationError):
            self.service.submit_report(
                self.student.id, "category", 1, "Spam"
            )

        # Nieprawidłowy identyfikator.
        with self.assertRaises(ValidationError):
            self.service.submit_report(
                self.student.id, "post", -1, "Spam"
            )

        self.assertEqual(Report.objects.count(), 0)

    # ==========================================
    # TESTY KOLEJKI MODERATORA
    # ==========================================

    def test_kolejka_zgloszen(self):
        zgloszenie = self.utworz_zgloszenie()

        kolejka = self.service.get_pending_reports(
            self.moderator.id
        )

        self.assertEqual(list(kolejka), [zgloszenie])

    def test_pusta_kolejka(self):
        kolejka = self.service.get_pending_reports(
            self.moderator.id
        )

        self.assertEqual(kolejka.count(), 0)

    def test_kolejka_bez_uprawnien(self):
        # Student nie może przeglądać zgłoszeń.
        with self.assertRaises(PermissionDenied):
            self.service.get_pending_reports(self.student.id)

        # Gość również nie ma dostępu.
        with self.assertRaises(PermissionDenied):
            self.service.get_pending_reports(None)

    def test_kolejka_pomija_rozpatrzone(self):
        zgloszenie = self.utworz_zgloszenie()

        self.service.review_report(
            self.moderator.id,
            zgloszenie.id,
            Report.Status.DISMISSED,
        )

        kolejka = self.service.get_pending_reports(
            self.moderator.id
        )

        self.assertEqual(kolejka.count(), 0)

    def test_kolejnosc_zgloszen(self):
        # Najstarsze zgłoszenia powinny być pierwsze.
        pierwsze = self.utworz_zgloszenie()

        drugie = self.service.submit_report(
            self.student.id,
            "comment",
            self.komentarz.id,
            "Naruszenie regulaminu",
        )

        kolejka = self.service.get_pending_reports(
            self.moderator.id
        )

        self.assertEqual(list(kolejka), [pierwsze, drugie])

    # ==========================================
    # TESTY ROZPATRYWANIA ZGŁOSZEŃ
    # ==========================================

    def test_odrzucenie_zgloszenia(self):
        zgloszenie = self.utworz_zgloszenie()

        self.service.review_report(
            self.moderator.id,
            zgloszenie.id,
            Report.Status.DISMISSED,
        )

        # Pobieramy aktualne dane z bazy.
        zgloszenie.refresh_from_db()

        self.assertEqual(
            zgloszenie.status, Report.Status.DISMISSED
        )
        self.assertEqual(
            zgloszenie.reviewed_by_id, self.moderator.id
        )
        self.assertIsNotNone(zgloszenie.reviewed_at)

        # Odrzucenie zgłoszenia nie ukrywa treści.
        self.assertFalse(
            self.lookup.get_target("post", self.post.id).hidden
        )

    def test_ukrycie_posta(self):
        zgloszenie = self.utworz_zgloszenie()

        self.service.review_report(
            self.moderator.id,
            zgloszenie.id,
            Report.Status.RESOLVED,
        )

        zgloszenie.refresh_from_db()

        self.assertEqual(
            zgloszenie.status, Report.Status.RESOLVED
        )
        self.assertEqual(
            zgloszenie.reviewed_by_id, self.moderator.id
        )
        self.assertIsNotNone(zgloszenie.reviewed_at)

        # Sprawdzamy, czy post został ukryty w atrapie.
        self.assertTrue(
            self.lookup.get_target("post", self.post.id).hidden
        )

    def test_ukrycie_komentarza(self):
        zgloszenie = self.service.submit_report(
            self.student.id,
            "comment",
            self.komentarz.id,
            "Obraźliwa treść",
        )

        self.service.review_report(
            self.moderator.id,
            zgloszenie.id,
            Report.Status.RESOLVED,
        )

        zgloszenie.refresh_from_db()

        self.assertEqual(
            zgloszenie.status, Report.Status.RESOLVED
        )

        self.assertTrue(
            self.lookup.get_target(
                "comment", self.komentarz.id
            ).hidden
        )

    def test_ponowne_rozpatrzenie(self):
        zgloszenie = self.utworz_zgloszenie()

        self.service.review_report(
            self.moderator.id,
            zgloszenie.id,
            Report.Status.DISMISSED,
        )

        # Zakończonego zgłoszenia nie można rozpatrzyć ponownie.
        with self.assertRaises(ValidationError):
            self.service.review_report(
                self.moderator.id,
                zgloszenie.id,
                Report.Status.RESOLVED,
            )

        zgloszenie.refresh_from_db()

        self.assertEqual(
            zgloszenie.status, Report.Status.DISMISSED
        )

    def test_rozpatrzenie_bez_uprawnien(self):
        zgloszenie = self.utworz_zgloszenie()

        # Student nie może rozpatrywać zgłoszeń.
        with self.assertRaises(PermissionDenied):
            self.service.review_report(
                self.student.id,
                zgloszenie.id,
                Report.Status.RESOLVED,
            )

        # Gość również nie może tego zrobić.
        with self.assertRaises(PermissionDenied):
            self.service.review_report(
                None,
                zgloszenie.id,
                Report.Status.RESOLVED,
            )

        zgloszenie.refresh_from_db()

        self.assertEqual(
            zgloszenie.status, Report.Status.PENDING
        )

    def test_nieprawidlowa_decyzja(self):
        zgloszenie = self.utworz_zgloszenie()

        with self.assertRaises(ValidationError):
            self.service.review_report(
                self.moderator.id,
                zgloszenie.id,
                "nieprawidlowa_decyzja",
            )

        zgloszenie.refresh_from_db()

        self.assertEqual(
            zgloszenie.status, Report.Status.PENDING
        )

    def test_nieistniejace_zgloszenie(self):
        with self.assertRaises(ValidationError):
            self.service.review_report(
                self.moderator.id,
                999,
                Report.Status.RESOLVED,
            )

    def test_tresc_juz_ukryta(self):
        zgloszenie = self.utworz_zgloszenie()

        # Symulujemy wcześniejsze ukrycie treści.
        self.moderation.hide_content("post", self.post.id)

        self.service.review_report(
            self.moderator.id,
            zgloszenie.id,
            Report.Status.RESOLVED,
        )

        zgloszenie.refresh_from_db()

        self.assertEqual(
            zgloszenie.status, Report.Status.RESOLVED
        )

    def test_brak_tresci_przy_rozpatrywaniu(self):
        zgloszenie = self.utworz_zgloszenie()

        # Symulujemy brak treści w module dostarczającym dane.
        self.lookup.tresci.pop(("post", self.post.id))

        with self.assertRaises(ValidationError):
            self.service.review_report(
                self.moderator.id,
                zgloszenie.id,
                Report.Status.RESOLVED,
            )

        zgloszenie.refresh_from_db()

        self.assertEqual(
            zgloszenie.status, Report.Status.PENDING
        )
        self.assertIsNone(zgloszenie.reviewed_at)

    def test_nieudane_ukrywanie(self):
        zgloszenie = self.utworz_zgloszenie()

        # Symulujemy niepowodzenie operacji ukrywania.
        with patch.object(
            self.moderation,
            "hide_content",
            return_value=False,
        ):
            with self.assertRaises(ValidationError):
                self.service.review_report(
                    self.moderator.id,
                    zgloszenie.id,
                    Report.Status.RESOLVED,
                )

        zgloszenie.refresh_from_db()

        # Nieudana operacja nie może zmienić statusu.
        self.assertEqual(
            zgloszenie.status, Report.Status.PENDING
        )
        self.assertIsNone(zgloszenie.reviewed_by_id)
        self.assertIsNone(zgloszenie.reviewed_at)

    def test_administrator_moze_rozpatrzyc(self):
        # Nadajemy użytkownikowi rolę administratora.
        self.access.add_user(self.autor.id, "admin")

        zgloszenie = self.utworz_zgloszenie()

        self.service.review_report(
            self.autor.id,
            zgloszenie.id,
            Report.Status.DISMISSED,
        )

        zgloszenie.refresh_from_db()

        self.assertEqual(
            zgloszenie.status, Report.Status.DISMISSED
        )
        self.assertEqual(
            zgloszenie.reviewed_by_id, self.autor.id
        )
