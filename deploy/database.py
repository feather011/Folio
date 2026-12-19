"""Binary-safe PostgreSQL backups for a single local Folio Compose project."""
import argparse
import hashlib
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["backup", "restore"])
    parser.add_argument("archive", type=Path)
    parser.add_argument("--project", required=True)
    parser.add_argument("--env-file", default=".env")
    args = parser.parse_args()
    compose = ["docker", "compose", "--env-file", args.env_file, "-p", args.project]
    db = [*compose, "exec", "-T", "db"]
    archive = args.archive.resolve()
    checksum = archive.with_name(archive.name + ".sha256")

    def read(*cmd):
        return subprocess.check_output(cmd, cwd=ROOT, text=True).strip()

    if args.action == "backup":
        if checksum.exists() or archive.exists():
            raise SystemExit("Use a new backup name. No overwrite allowed.")
        archive.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        # PowerShell 5.1 的管道会把二进制流当成文本，此处直接使用文件描述符。
        archive.touch(mode=0o600, exist_ok=False)
        with archive.open("wb") as out:
            subprocess.run([*db, "pg_dump", "-U", "folio", "-d", "folio", "-Fc",
                            "--no-privileges", "--no-comments"], cwd=ROOT, stdout=out, check=True)
        with archive.open("rb") as source:
            subprocess.run([*db, "pg_restore", "--list"], cwd=ROOT, stdin=source,
                           stdout=subprocess.DEVNULL, check=True)
        with checksum.open("x", encoding="ascii") as out:
            out.write(digest(archive) + "\n")
        print("Backup checked. Keep the matching owner configuration separately.")
        return

    if digest(archive) != checksum.read_text(encoding="ascii").strip():
        raise SystemExit("Backup checksum mismatch.")
    running = set(read(*compose, "ps", "--services", "--status", "running").splitlines())
    if running != {"db"}:
        raise SystemExit("Restore only into a separate new project running db alone.")
    count = read(*db, "psql", "-U", "folio", "-d", "folio", "-Atqc",
                 "SELECT count(*) FROM pg_tables WHERE schemaname NOT IN ('pg_catalog','information_schema')")
    if count != "0":
        raise SystemExit("Refusing nonempty target.")
    # 不发 DROP 或清库命令，任一对象冲突都会回滚整个还原事务。
    with archive.open("rb") as source:
        subprocess.run([*db, "pg_restore", "-U", "folio", "-d", "folio",
                        "--single-transaction", "--no-owner", "--no-privileges", "--no-comments"],
                       cwd=ROOT, stdin=source, check=True)
    print("Restored. Start services to migrate, then verify the original owner and pages.")


if __name__ == "__main__":
    main()
