"""Create .env from .env.example with random passwords. Never overwrites an existing .env."""
import base64
import contextlib
import os
import secrets
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
target = ROOT / ".env"
if target.exists():
    raise SystemExit(".env already exists; leaving it alone. Edit it by hand to change your API key.")

key = input("Paste your NTA API key (or press Enter to add it later): ").strip()
values = {"NTA_API_KEY": key,
          "AIRFLOW_FERNET_KEY": base64.urlsafe_b64encode(os.urandom(32)).decode()}
lines = []
for line in (ROOT / ".env.example").read_text(encoding="utf-8").splitlines():
    name, equals, value = line.partition("=")
    if equals and not line.startswith("#") and not value:
        if name in values:
            line = f"{name}={values[name]}"
        elif name.endswith(("_PASSWORD", "_KEY", "_SECRET")):
            line = f"{name}={secrets.token_hex(16)}"
    lines.append(line)
target.write_text("\n".join(lines) + "\n", encoding="utf-8")
# When run through Docker the file would belong to root; hand it to the folder's owner.
if hasattr(os, "chown"):
    owner = ROOT.stat()
    with contextlib.suppress(OSError):      # some Windows and Mac mounts do not allow it
        os.chown(target, owner.st_uid, owner.st_gid)
        os.chmod(target, 0o600)
print("Created .env. Your Airflow login is user 'admin'; the password is AIRFLOW_ADMIN_PASSWORD in .env.")
