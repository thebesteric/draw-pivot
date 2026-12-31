import hashlib

from pwdlib import PasswordHash

ROOT_USERNAME = "root"
passwords = PasswordHash.recommended()


def token_digest(token: str) -> str:
    """计算会话令牌的摘要，用于存储和查询会话。"""
    return hashlib.sha256(token.encode()).hexdigest()
