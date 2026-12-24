from core.license import is_licensed


def test_is_licensed_is_always_true_for_now():
    assert is_licensed() is True
