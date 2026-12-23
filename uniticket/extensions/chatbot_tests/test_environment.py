from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase
from django.urls import URLResolver, get_resolver


class EnvironmentTests(SimpleTestCase):
    """uniTicket starts with our settings and loads all its URLs and views."""

    def test_uniticket_is_installed(self):
        self.assertIn("uni_ticket", settings.INSTALLED_APPS)

    def test_urls_and_views_load(self):
        def assert_views_load(patterns):
            for pattern in patterns:
                if isinstance(pattern, URLResolver):
                    assert_views_load(pattern.url_patterns)
                else:
                    self.assertTrue(callable(pattern.callback), str(pattern))

        patterns = get_resolver().url_patterns
        self.assertTrue(patterns)
        assert_views_load(patterns)


class NavigationTests(TestCase):
    def test_the_login_page_reloads_so_that_the_widget_starts_again(self):
        self.assertNotContains(self.client.get("/local/login/"), "hx-boost")

        self.client.force_login(get_user_model().objects.create_user(username="navigation-user"))
        self.assertContains(self.client.get("/dashboard/"), 'id="uniticket-navigation" hx-boost="true"')
