from onegosurf.keyboards import equipment_menu


def test_equipment_callback_data_fits_telegram_limit() -> None:
    keyboard = equipment_menu("12345678-1234-1234-1234-123456789012", set())
    for row in keyboard.inline_keyboard:
        for button in row:
            if button.callback_data:
                assert len(button.callback_data.encode()) <= 64
