"""Prepare a local owner and pinned tokenizer. Never print or replace secrets."""
import argparse
import hashlib
from pathlib import Path
import secrets
from urllib.request import urlopen
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
REVISION = "fdbdb0320177f59749e02fd66fbdc86082872ef0"
DIGEST = "def76fb086971c7867b829c23a26261e38d9d74e02139253b38aeb9df8b4b50a"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tokenizer", type=Path, help="Previously downloaded Qwen3-Embedding-0.6B tokenizer.json")
    args = parser.parse_args()
    private = ROOT / ".local" / "folio"
    private.mkdir(mode=0o700, parents=True, exist_ok=True)
    target = private / "tokenizer.json"
    if target.exists() or args.tokenizer:
        data = (target if target.exists() else args.tokenizer).read_bytes()
    else:
        url = f"https://huggingface.co/Qwen/Qwen3-Embedding-0.6B/resolve/{REVISION}/tokenizer.json"
        with urlopen(url, timeout=90) as response:
            data = response.read(16 * 1024 * 1024)
    if hashlib.sha256(data).hexdigest() != DIGEST:
        raise SystemExit("Unexpected tokenizer digest. No file replaced.")
    if not target.exists():
        with target.open("xb") as stream:
            stream.write(data)
    env = ROOT / ".env"
    if env.exists():
        print("Tokenizer verified. Existing .env preserved.")
        return
    config = (ROOT / ".env.example").read_text(encoding="utf-8")
    values = {"FOLIO_LOCAL_OWNER_ID": str(uuid4())}
    for key in ("FOLIO_ADMIN_PASSWORD", "FOLIO_DB_PASSWORD", "FOLIO_LOCAL_ACCESS_TOKEN"):
        values[key] = secrets.token_hex(32)
    for key, value in values.items():
        config = config.replace(f"{key}=\n", f"{key}={value}\n")
    env.touch(mode=0o600, exist_ok=False)
    env.write_text(config, encoding="utf-8")
    print("Created .env. Protect it and back it up separately.")


if __name__ == "__main__":
    main()
