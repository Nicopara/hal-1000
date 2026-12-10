import argparse
import shutil
import subprocess
from pathlib import Path


def resolve_bin(name: str) -> str:
    return shutil.which(name) or name


def diff_churn(repo: Path, rel_path: str) -> int:
    try:
        proc = subprocess.run(
            [resolve_bin("git"), "diff", "HEAD", "--numstat", "--", rel_path],
            cwd=str(repo),
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return 0
    total = 0
    for line in proc.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) >= 2 and parts[0].isdigit() and parts[1].isdigit():
            total += int(parts[0]) + int(parts[1])
    return total


def normalize_file_to_head(repo: Path, rel_path: str) -> tuple[str, int, int]:
    """Compare LF vs CRLF variants against HEAD --numstat and keep the lower-churn one."""
    fp = repo / rel_path
    if not fp.is_file():
        return "missing", 0, 0

    raw = fp.read_bytes()
    if b"\x00" in raw:
        return "binary", 0, 0

    lf_bytes = raw.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    crlf_bytes = lf_bytes.replace(b"\n", b"\r\n")

    fp.write_bytes(lf_bytes)
    lf_churn = diff_churn(repo, rel_path)

    fp.write_bytes(crlf_bytes)
    crlf_churn = diff_churn(repo, rel_path)

    if lf_churn <= crlf_churn:
        fp.write_bytes(lf_bytes)
        return "LF", lf_churn, crlf_churn
    return "CRLF", lf_churn, crlf_churn


def main() -> None:
    parser = argparse.ArgumentParser(description="Preserve per-file LF/CRLF matching git HEAD")
    parser.add_argument("--repo", required=True)
    parser.add_argument("files", nargs="+")
    args = parser.parse_args()

    repo = Path(args.repo).resolve()
    for rel in args.files:
        chosen, lf_c, crlf_c = normalize_file_to_head(repo, rel)
        print(f"{rel}: kept {chosen} (LF churn={lf_c}, CRLF churn={crlf_c})")


if __name__ == "__main__":
    main()
