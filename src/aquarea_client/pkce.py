"""PKCE, the proof that the sign-in that ends is the one that started (RFC 7636).

The login sends a challenge to Panasonic ID first, and the verifier it came
from at the end, when it swaps the authorisation code for tokens.
"""

import base64
import hashlib
import secrets
import string
from dataclasses import dataclass, field

# Letters and digits only, as the app uses: safe in a URL without escaping
ALPHABET = string.ascii_letters + string.digits
VERIFIER_LENGTH = 43  # RFC 7636's shortest
STATE_LENGTH = 20


def random_string(length: int) -> str:
    """length random letters and digits, from the system's secure source."""
    if length < 1:
        raise ValueError("length must be at least 1")
    return "".join(secrets.choice(ALPHABET) for _ in range(length))


def challenge_for(verifier: str) -> str:
    """The S256 challenge: the verifier's SHA-256, URL-safe base64, no padding."""
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


@dataclass(frozen=True, slots=True)
class Pkce:
    """One sign-in's verifier, its challenge, and the state that ties it together."""

    verifier: str = field(default_factory=lambda: random_string(VERIFIER_LENGTH))
    state: str = field(default_factory=lambda: random_string(STATE_LENGTH))

    @property
    def challenge(self) -> str:
        return challenge_for(self.verifier)

    def __repr__(self) -> str:
        # The verifier is a secret until the sign-in is over: never in a log
        return "Pkce(verifier=…, state=…)"
