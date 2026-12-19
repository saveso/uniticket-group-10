from unittest.mock import Mock, patch
from types import SimpleNamespace
from django.test import SimpleTestCase
from extensions.assistant.context import _get_identifier, get_user_context


class UserContextTest(SimpleTestCase):

    @patch("extensions.assistant.context.EMPLOYEE_ATTRIBUTE_NAME", "employee_id")
    def test_employee_identifier(self):
        user = Mock()
        user.employee_id = "12345"

        identifier, is_employee = _get_identifier(user)

        self.assertEqual(identifier, 12345)
        self.assertTrue(is_employee)

    @patch("extensions.assistant.context.USER_ATTRIBUTE_NAME", "user_id")
    @patch("extensions.assistant.context.EMPLOYEE_ATTRIBUTE_NAME", "employee_id")
    def test_regular_user_identifier(self):
        user = Mock()
        user.employee_id = None
        user.user_id = "67890"

        identifier, is_employee = _get_identifier(user)

        self.assertEqual(identifier, 67890)
        self.assertFalse(is_employee)

    @patch("extensions.assistant.context.USER_ATTRIBUTE_NAME", "user_id")
    @patch("extensions.assistant.context.EMPLOYEE_ATTRIBUTE_NAME", "employee_id")
    def test_missing_identifier(self):
        user = Mock()
        user.employee_id = None
        user.user_id = None

        self.assertEqual(_get_identifier(user), (None, False))

    @patch("extensions.assistant.context.USER_ATTRIBUTE_NAME", "user_id")
    @patch("extensions.assistant.context.EMPLOYEE_ATTRIBUTE_NAME", "employee_id")
    def test_identifier_that_is_not_a_number_is_skipped(self):
        user = Mock()
        user.employee_id = "EXT-12"
        user.user_id = "67890"

        self.assertEqual(_get_identifier(user), (67890, False))

    @patch("extensions.assistant.context.USER_ATTRIBUTE_NAME", "user_id")
    @patch("extensions.assistant.context.EMPLOYEE_ATTRIBUTE_NAME", "employee_id")
    def test_user_without_identifier_keeps_the_other_data(self):
        # come l'account locale "utente": niente matricola e niente codice fiscale, ma nome ed email ci sono
        request = SimpleNamespace(user=SimpleNamespace(
            first_name="mario", last_name="rossi", email="mario.rossi@example.com",
            taxpayer_id=None, employee_id=None, user_id=None,
        ))
        self.assertEqual(get_user_context(request), {
            "first_name": "mario",
            "last_name": "rossi",
            "email": "mario.rossi@example.com",
            "taxpayer_data": None,
            "identifier": None,
            "is_employee": False,
            "memory": None,
        })

    def test_get_user_context_without_authenticated_user(self):
        request = Mock()
        request.user = None

        result = get_user_context(request)

        self.assertEqual(result, {})

    @patch("extensions.assistant.context._get_identifier", return_value=(12345, True))
    def test_context_contains_decoded_taxpayer_data(self, identifier):
        request = SimpleNamespace(user=SimpleNamespace(
            first_name="Fabio", last_name="Caccamo", email="fabio@example.com",
            taxpayer_id="CCCFBA85D03L219P",
        ))
        result = get_user_context(request)
        self.assertNotIn("taxpayer_id", result)
        self.assertEqual(result["taxpayer_data"]["taxpayer_id"], "CCCFBA85D03L219P")
        self.assertEqual(result["taxpayer_data"]["country"], "Italia")

    @patch("extensions.assistant.context._get_identifier", return_value=(12345, True))
    def test_invalid_taxpayer_id_preserves_other_user_data(self, identifier):
        for code in (None, "", "invalid"):
            with self.subTest(code=code):
                request = SimpleNamespace(user=SimpleNamespace(
                    first_name="Fabio", last_name="Caccamo", email="fabio@example.com",
                    taxpayer_id=code,
                ))
                result = get_user_context(request)
                self.assertEqual(result["first_name"], "Fabio")
                self.assertIsNone(result["taxpayer_data"])
