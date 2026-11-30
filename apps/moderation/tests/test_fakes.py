from django.test import SimpleTestCase

from core.contracts import ContentRef
from .fakes import (
    FakeContentLookup,
    FakeAccessChecker,
    FakeContentModeration,
)


class TestAtrapy(SimpleTestCase):
    """Testy sprawdzające działanie trzech atrap modułu M6."""

    def setUp(self):
        # Przygotowanie atrap przed każdym testem.
        self.lookup = FakeContentLookup()
        self.access = FakeAccessChecker()
        self.moderation = FakeContentModeration(self.lookup)

        # Tworzymy przykładowy post i komentarz.
        self.post = ContentRef(
            kind="post", id=1, author_id=10
        )
        self.komentarz = ContentRef(
            kind="comment", id=1, author_id=20
        )

        self.lookup.add_target(self.post)
        self.lookup.add_target(self.komentarz)

        # Tworzymy użytkowników o różnych rolach.
        self.access.add_user(10, "user")
        self.access.add_user(20, "moderator")
        self.access.add_user(30, "admin")

    def test_wyszukiwanie_tresci(self):
        # Sprawdzamy odnalezienie posta i komentarza.
        self.assertEqual(
            self.lookup.get_target("post", 1), self.post
        )
        self.assertEqual(
            self.lookup.get_target("comment", 1), self.komentarz
        )

    def test_brak_tresci(self):
        # Nieistniejący post powinien zwrócić None.
        self.assertIsNone(self.lookup.get_target("post", 999))

    def test_uprawnienia(self):
        # Student nie może wykonywać czynności moderatora.
        self.assertTrue(self.access.has_role(10, "user"))
        self.assertFalse(self.access.has_role(10, "moderator"))

        # Moderator i administrator mają odpowiednie uprawnienia.
        self.assertTrue(self.access.has_role(20, "moderator"))
        self.assertTrue(self.access.has_role(30, "moderator"))

        # Gość nie posiada uprawnień użytkownika.
        self.assertFalse(self.access.has_role(None, "user"))

    def test_autorstwo(self):
        # Sprawdzamy, kto jest autorem posta.
        self.assertTrue(self.access.is_author(10, self.post))
        self.assertFalse(self.access.is_author(20, self.post))

    def test_ukrywanie_posta(self):
        # Ukrywamy post i sprawdzamy jego nowy stan.
        self.assertTrue(self.moderation.hide_content("post", 1))
        self.assertTrue(self.lookup.get_target("post", 1).hidden)

    def test_ukrywanie_komentarza(self):
        # Ukrywamy komentarz i sprawdzamy jego nowy stan.
        self.assertTrue(self.moderation.hide_content("comment", 1))
        self.assertTrue(self.lookup.get_target("comment", 1).hidden)

    def test_ukrywanie_nieistniejacej_tresci(self):
        # Nie można ukryć treści, która nie istnieje.
        self.assertFalse(self.moderation.hide_content("post", 999))
