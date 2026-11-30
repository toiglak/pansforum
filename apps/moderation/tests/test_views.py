from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, Client
from django.urls import reverse

from apps.categories.models import Category
from apps.posts.models import Post
from apps.moderation.models import Report
from apps.moderation.services import ModerationService

from core.contracts import ContentRef

from .fakes import (
    FakeAccessChecker,
    FakeContentLookup,
    FakeContentModeration,
)


class TestModerationViews(TestCase):
    """Testy formularza, panelu i uprawnień modułu M6."""

    def setUp(self):
        # Przygotowujemy zależności testowe.
        self.access = FakeAccessChecker()
        self.lookup = FakeContentLookup()
        self.moderation = FakeContentModeration(self.lookup)

        self.service = ModerationService(
            self.access,
            self.lookup,
            self.moderation,
        )

        # Podstawiamy serwis korzystający z atrap w widokach.
        podmiana = patch(
            "apps.moderation.views.get_service",
            return_value=self.service,
        )
        podmiana.start()
        self.addCleanup(podmiana.stop)

        # Tworzymy użytkowników testowych.
        User = get_user_model()

        self.student = User.objects.create_user(username="student")
        self.moderator = User.objects.create_user(username="moderator")

        self.access.add_user(self.student.id, "user")
        self.access.add_user(self.moderator.id, "moderator")

        # Przygotowujemy przykładową treść.
        kategoria = Category.objects.create(
            name="Testy",
            slug="testy",
        )

        self.post = Post.objects.create(
            author=self.student,
            category=kategoria,
            title="Post testowy",
            body="Przykładowa treść.",
        )

        self.lookup.add_target(
            ContentRef(
                kind="post",
                id=self.post.id,
                author_id=self.student.id,
            )
        )

        # Przygotowujemy adresy testowanych stron.
        self.form_url = reverse(
            "moderation:submit_report",
            args=["post", self.post.id],
        )

        self.queue_url = reverse("moderation:report_queue")

    def utworz_zgloszenie(self):
        """Metoda pomocnicza tworząca zgłoszenie."""
        return self.service.submit_report(
            self.student.id,
            "post",
            self.post.id,
            "Spam",
        )

    def test_formularz_dla_studenta(self):
        self.client.force_login(self.student)

        odpowiedz = self.client.get(self.form_url)

        self.assertEqual(odpowiedz.status_code, 200)
        self.assertContains(odpowiedz, "Wyślij zgłoszenie")

    def test_formularz_dla_goscia(self):
        # Gość powinien zostać przekierowany do logowania.
        odpowiedz = self.client.get(self.form_url)

        self.assertEqual(odpowiedz.status_code, 302)
        self.assertIn("/accounts/login/", odpowiedz.url)

    def test_wyslanie_zgloszenia(self):
        self.client.force_login(self.student)

        odpowiedz = self.client.post(
            self.form_url,
            {"reason": "Spam"},
        )

        self.assertEqual(odpowiedz.status_code, 302)
        self.assertEqual(Report.objects.count(), 1)
        self.assertEqual(
            Report.objects.get().status,
            Report.Status.PENDING,
        )

    def test_pusty_formularz(self):
        self.client.force_login(self.student)

        odpowiedz = self.client.post(
            self.form_url,
            {"reason": ""},
        )

        self.assertEqual(odpowiedz.status_code, 200)
        self.assertContains(odpowiedz, "Podaj powód zgłoszenia.")
        self.assertEqual(Report.objects.count(), 0)

    def test_panel_dla_studenta(self):
        self.client.force_login(self.student)

        odpowiedz = self.client.get(self.queue_url)

        self.assertEqual(odpowiedz.status_code, 403)

    def test_historia_dla_studenta(self):
        self.client.force_login(self.student)

        odpowiedz = self.client.get(
            self.queue_url,
            {"tab": "history"},
        )

        self.assertEqual(odpowiedz.status_code, 403)

    def test_panel_dla_moderatora(self):
        self.client.force_login(self.moderator)
        self.utworz_zgloszenie()

        odpowiedz = self.client.get(self.queue_url)

        self.assertEqual(odpowiedz.status_code, 200)
        self.assertContains(odpowiedz, "Post testowy")
        self.assertContains(odpowiedz, "Odrzuć zgłoszenie")
        self.assertContains(odpowiedz, "Ukryj treść")

    def test_odrzucenie_zgloszenia(self):
        self.client.force_login(self.moderator)
        zgloszenie = self.utworz_zgloszenie()

        adres = reverse(
            "moderation:review_report",
            args=[zgloszenie.id],
        )

        odpowiedz = self.client.post(
            adres,
            {"decision": "dismissed"},
        )

        zgloszenie.refresh_from_db()

        self.assertEqual(odpowiedz.status_code, 302)
        self.assertEqual(
            zgloszenie.status,
            Report.Status.DISMISSED,
        )

    def test_ukrycie_tresci(self):
        self.client.force_login(self.moderator)
        zgloszenie = self.utworz_zgloszenie()

        adres = reverse(
            "moderation:review_report",
            args=[zgloszenie.id],
        )

        odpowiedz = self.client.post(
            adres,
            {"decision": "resolved"},
        )

        zgloszenie.refresh_from_db()

        self.assertEqual(odpowiedz.status_code, 302)
        self.assertEqual(
            zgloszenie.status,
            Report.Status.RESOLVED,
        )

        # Sprawdzamy ukrycie treści w atrapie.
        self.assertTrue(
            self.lookup.get_target("post", self.post.id).hidden
        )

    def test_historia_zgloszen(self):
        self.client.force_login(self.moderator)

        odrzucone = self.utworz_zgloszenie()
        oczekujace = self.utworz_zgloszenie()

        self.service.review_report(
            self.moderator.id,
            odrzucone.id,
            Report.Status.DISMISSED,
        )

        odpowiedz = self.client.get(
            self.queue_url,
            {"tab": "history"},
        )

        self.assertEqual(odpowiedz.status_code, 200)
        self.assertEqual(
            list(odpowiedz.context["reports"]),
            [odrzucone],
        )

        self.assertNotIn(
            oczekujace,
            odpowiedz.context["reports"],
        )

        self.assertNotContains(odpowiedz, "Odrzuć zgłoszenie")

    def test_rozpatrywanie_przez_studenta(self):
        self.client.force_login(self.student)
        zgloszenie = self.utworz_zgloszenie()

        adres = reverse(
            "moderation:review_report",
            args=[zgloszenie.id],
        )

        odpowiedz = self.client.post(
            adres,
            {"decision": "resolved"},
        )

        self.assertEqual(odpowiedz.status_code, 403)

        zgloszenie.refresh_from_db()

        self.assertEqual(
            zgloszenie.status,
            Report.Status.PENDING,
        )

    def test_zakaz_rozpatrywania_przez_get(self):
        # Rozpatrywanie wymaga metody POST.
        self.client.force_login(self.moderator)
        zgloszenie = self.utworz_zgloszenie()

        adres = reverse(
            "moderation:review_report",
            args=[zgloszenie.id],
        )

        odpowiedz = self.client.get(adres)

        self.assertEqual(odpowiedz.status_code, 405)

    def test_zabezpieczenie_csrf(self):
        # Żądanie bez tokenu CSRF powinno zostać odrzucone.
        klient = Client(enforce_csrf_checks=True)
        klient.force_login(self.moderator)

        zgloszenie = self.utworz_zgloszenie()

        adres = reverse(
            "moderation:review_report",
            args=[zgloszenie.id],
        )

        odpowiedz = klient.post(
            adres,
            {"decision": "resolved"},
        )

        self.assertEqual(odpowiedz.status_code, 403)
