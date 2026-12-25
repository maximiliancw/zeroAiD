import pytest

from zeroaid.config import _keychain


@pytest.fixture(autouse=True)
def fresh_keychain():
    """The keychain cache is process-wide: no test may see another's key."""
    _keychain.cache_clear()
    yield
    _keychain.cache_clear()
