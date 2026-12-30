import hashlib

from pwdlib import PasswordHash

passwords = PasswordHash.recommended()


def token_digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
