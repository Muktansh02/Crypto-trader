from __future__ import annotations

from app.core.password_policy import validate_password


def test_strong_password_passes(test_settings):
    result = validate_password("Str0ng!Passw0rd#2026", test_settings)
    assert result.is_valid
    assert result.errors == []


def test_too_short_password_fails(test_settings):
    result = validate_password("Sh0rt!", test_settings)
    assert not result.is_valid
    assert any("at least" in e for e in result.errors)


def test_missing_special_char_fails(test_settings):
    result = validate_password("NoSpecialChar123", test_settings)
    assert not result.is_valid
    assert any("special character" in e for e in result.errors)


def test_missing_digit_fails(test_settings):
    result = validate_password("NoDigitsHere!!", test_settings)
    assert not result.is_valid
    assert any("digit" in e for e in result.errors)


def test_common_password_fails(test_settings):
    result = validate_password("password123", test_settings)
    assert not result.is_valid
    assert any("too common" in e for e in result.errors)


def test_password_containing_email_local_part_fails(test_settings):
    result = validate_password("Alice123!Secure", test_settings, email="alice@example.com")
    assert not result.is_valid
    assert any("email" in e for e in result.errors)
