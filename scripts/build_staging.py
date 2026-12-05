"""Build a portable Python staging application, excluding credentials and runtime data."""
import argparse
import compileall
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--version", default="0.2.0-staging.1")
    args = parser.parse_args()
    if not compileall.compile_dir(ROOT / "app", quiet=1):
        raise SystemExit("Python compilation failed")
    output = ROOT / "build" / "staging"
    if output.exists():
        shutil.rmtree(output)
    shutil.copytree(ROOT / "app", output / "app", ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    for name in ("Dockerfile", "compose.yaml", ".dockerignore", ".env.example", "requirements.txt", "README.md", "STAGING.md", "PAYMENT_API.md"):
        shutil.copy2(ROOT / name, output / name)
    (output / "RELEASE.json").write_text(json.dumps({"version":args.version,"environment":"staging",
        "payment_mode":"test","entrypoint":"python -m app.server"},indent=2)+"\n")
    print("Staging build ready: build/staging/")
    print("Entrypoint: python -m app.server (Python 3.10+; install requirements.txt)")
    print("Payment mode: TEST ONLY; no live charges or fulfilment")

if __name__ == "__main__":
    main()
