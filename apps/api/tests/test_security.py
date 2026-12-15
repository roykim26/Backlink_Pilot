from app.security import (
    constant_time_equals,
    generate_csrf_token,
    generate_session_token,
    hash_password,
    hash_token,
    validate_password_strength,
    verify_password,
)


def test_argon2id_hash_and_verify():
    hashed = hash_password("CorrectHorse!2026")
    assert hashed.startswith("$argon2id$")
    assert "CorrectHorse" not in hashed
    assert verify_password("CorrectHorse!2026", hashed) is True
    assert verify_password("WrongPassword!2026", hashed) is False
    assert verify_password("anything", "not-a-hash") is False


def test_tokens_are_random_and_hashed_with_sha256():
    a, b = generate_session_token(), generate_session_token()
    assert a != b and len(a) >= 40
    assert len(hash_token(a)) == 64 and hash_token(a) == hash_token(a)
    assert hash_token(a) != a
    assert generate_csrf_token() != generate_csrf_token()


def test_password_strength_rules():
    assert validate_password_strength("Abcd1234!xyzQ") == []
    assert validate_password_strength("short1A!") != []
    assert validate_password_strength("aaaaaaaaaaaaaaa") != []
    assert validate_password_strength(" " + "Abcd1234!xyz" + " ") != []
    assert validate_password_strength("a" * 129) != []


def test_constant_time_equals():
    assert constant_time_equals("abc", "abc") is True
    assert constant_time_equals("abc", "abd") is False

