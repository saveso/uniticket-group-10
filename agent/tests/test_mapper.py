from app.ag_ui.mapper import map_conversation_context


def test_user_without_identifier_keeps_name_and_email():
    context = map_conversation_context({"user": {
        "first_name": "mario", "last_name": "rossi", "email": "mario.rossi@example.com",
        "taxpayer_data": None, "identifier": None, "is_employee": False,
    }})
    user = context["user"]
    assert (user.first_name, user.last_name, user.email) == ("mario", "rossi", "mario.rossi@example.com")
    assert user.identifier is None
    assert user.is_employee is False


def test_identifier_is_kept_only_when_it_is_a_positive_number():
    for raw, expected in ((676767, 676767), (0, None), (-3, None), ("676767", None), (True, None)):
        user = map_conversation_context({"user": {"identifier": raw}})["user"]
        assert user.identifier == expected, raw


def test_empty_user_context_is_still_valid():
    user = map_conversation_context({})["user"]
    assert (user.first_name, user.email, user.identifier) == ("", "", None)
