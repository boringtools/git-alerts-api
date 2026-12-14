"""Integration tokens are stored through these two functions."""
import pytest
from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings

from core.crypto import decrypt, encypt

TOKEN = "ghp_exampletoken0123456789"


def test_round_trip_returns_the_original_value():
    assert decrypt(encypt(TOKEN)) == TOKEN


def test_ciphertext_does_not_contain_the_plaintext():
    ciphertext = encypt(TOKEN)

    assert ciphertext != TOKEN
    assert TOKEN not in ciphertext


def test_same_value_encrypts_differently_each_time():
    assert encypt(TOKEN) != encypt(TOKEN)


def test_none_passes_through():
    assert encypt(None) is None
    assert decrypt(None) is None


def test_uses_the_configured_encryption_key():
    ciphertext = encypt(TOKEN)

    assert Fernet(settings.ENCRYPTION_KEY).decrypt(ciphertext.encode()).decode() == TOKEN


def test_tampered_ciphertext_is_rejected():
    ciphertext = encypt(TOKEN)
    tampered = ciphertext[:-4] + ("AAAA" if not ciphertext.endswith("AAAA") else "BBBB")

    with pytest.raises(InvalidToken):
        decrypt(tampered)


def test_value_encrypted_with_another_key_is_rejected():
    foreign = Fernet(Fernet.generate_key()).encrypt(TOKEN.encode()).decode()

    with pytest.raises(InvalidToken):
        decrypt(foreign)
