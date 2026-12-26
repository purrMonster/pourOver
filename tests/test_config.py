import pytest

from pourover.config import MIN_TOKEN_LENGTH, inbound_token


@pytest.mark.parametrize("value", ["", "   ", "change-me-long-random-string", "REPLACE_ME", "short"])
def test_weak_inbound_tokens_are_refused(value):
    with pytest.raises(RuntimeError, match="POUROVER_INBOUND_TOKEN"):
        inbound_token({"POUROVER_INBOUND_TOKEN": value})


def test_missing_inbound_token_is_refused():
    with pytest.raises(RuntimeError):
        inbound_token({})


def test_a_long_random_token_is_kept():
    token = "x" * MIN_TOKEN_LENGTH
    assert inbound_token({"POUROVER_INBOUND_TOKEN": token}) == token
