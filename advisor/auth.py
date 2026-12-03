"""启动密码：很轻的一道门，防止网吧里别人顺手点开。

说明：这是本地门禁，不是加密。密码用 PBKDF2 存哈希，不存明文；
但源码是公开的，真要破解也就是时间问题——它挡的是「随手打开」，不是「有心逆向」。
"""
from __future__ import annotations

import hashlib
import hmac

SALT = b"hextech-advisor-v1"
ITER = 200_000
_HASH = None  # 首次启动时由 set_password 生成，或直接用内置哈希


def _hash(password: str) -> bytes:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), SALT, ITER)


# 内置密码的哈希（明文不落盘；改密码用 tools/set_password.py 重新生成）
PASSWORD_HASH = bytes.fromhex(
    "8854966a5048f39a0acb9da9b501484ac1e5b969fadbf1c6055375f397a9f193"
)


def verify(password: str) -> bool:
    if not password:
        return False
    return hmac.compare_digest(_hash(password), PASSWORD_HASH)


def main() -> None:
    """命令行自检：python -m advisor.auth 密码"""
    import sys
    print("ok" if verify(sys.argv[1] if len(sys.argv) > 1 else "") else "bad")


if __name__ == "__main__":
    main()
