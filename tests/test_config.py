from onegosurf.config import Settings


def test_admin_ids_are_parsed_from_csv() -> None:
    settings = Settings(bot_token="test", admin_ids="1, 22,333")
    assert settings.admin_ids == (1, 22, 333)


def test_single_numeric_admin_id_is_wrapped_in_tuple() -> None:
    settings = Settings(bot_token="test", admin_ids=1243974609)
    assert settings.admin_ids == (1243974609,)

