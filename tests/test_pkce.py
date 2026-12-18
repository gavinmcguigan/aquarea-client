import re

import pytest

from aquarea_client.pkce import Pkce, challenge_for, random_string


def test_challenge_as_rfc_7636_works_it_out():
    # The example in RFC 7636, appendix B
    verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    assert challenge_for(verifier) == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"


def test_challenge_has_no_padding_and_is_url_safe():
    for _ in range(50):
        challenge = challenge_for(random_string(43))
        assert len(challenge) == 43
        assert re.fullmatch(r"[A-Za-z0-9_-]+", challenge)


def test_random_string_letters_and_digits_of_its_length():
    for length in (1, 20, 43, 128):
        text = random_string(length)
        assert len(text) == length
        assert re.fullmatch(r"[A-Za-z0-9]+", text)


def test_random_strings_differ():
    assert len({random_string(43) for _ in range(100)}) == 100


@pytest.mark.parametrize("length", [0, -1])
def test_random_string_needs_a_length(length):
    with pytest.raises(ValueError):
        random_string(length)


def test_a_new_pkce():
    pkce = Pkce()
    assert len(pkce.verifier) == 43
    assert len(pkce.state) == 20
    assert pkce.challenge == challenge_for(pkce.verifier)


def test_each_sign_in_its_own():
    one, two = Pkce(), Pkce()
    assert one.verifier != two.verifier
    assert one.state != two.state


def test_pkce_never_shows_its_verifier():
    pkce = Pkce()
    assert pkce.verifier not in repr(pkce)
    assert pkce.state not in repr(pkce)
