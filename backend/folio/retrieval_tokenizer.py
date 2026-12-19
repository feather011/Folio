"""Pinned local Qwen tokenizer used to budget complete embedding inputs."""

from functools import lru_cache
from hashlib import sha256
import os
from pathlib import Path

from tokenizers import Tokenizer

TOKENIZER_SHA256 = "def76fb086971c7867b829c23a26261e38d9d74e02139253b38aeb9df8b4b50a"
TOKENIZER_REVISION = "fdbdb0320177f59749e02fd66fbdc86082872ef0"


class TokenizerUnavailable(RuntimeError):
    pass


@lru_cache(maxsize=2)
def _load(path: str, expected_hash: str) -> Tokenizer:
    try:
        data = Path(path).read_bytes()
    except OSError as error:
        raise TokenizerUnavailable("tokenizer_unavailable") from error
    if sha256(data).hexdigest() != expected_hash:
        raise TokenizerUnavailable("tokenizer_digest_mismatch")
    try:
        return Tokenizer.from_file(path)
    except Exception as error:
        raise TokenizerUnavailable("tokenizer_invalid") from error


def tokenizer_path() -> str:
    value = os.getenv("FOLIO_RETRIEVAL_TOKENIZER_JSON", "").strip()
    if not value:
        raise TokenizerUnavailable("tokenizer_unavailable")
    return str(Path(value).resolve())


def load_tokenizer() -> Tokenizer:
    """Worker 启动和分块共用同一份经过摘要校验的 tokenizer。"""
    return _load(tokenizer_path(), TOKENIZER_SHA256)


def token_count(text: str) -> int:
    return len(load_tokenizer().encode(text, add_special_tokens=False).ids)
