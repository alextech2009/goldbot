from core import crypto


def test_encrypt_decrypt_roundtrip():
    secret = "exness-password-123"
    token = crypto.encrypt(secret)
    assert token != secret
    assert crypto.decrypt(token) == secret


def test_key_is_stable_across_calls(tmp_path, monkeypatch):
    monkeypatch.setattr("core.crypto.get_data_dir", lambda: tmp_path)
    key1 = crypto.get_encryption_key()
    key2 = crypto.get_encryption_key()
    assert key1 == key2
