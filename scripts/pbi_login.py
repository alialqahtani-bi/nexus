"""Copy the read-only database password to the clipboard for Power BI.

Power BI Desktop asks for PostgreSQL credentials the first time it refreshes.
This prints the user name and copies the password (never printed) so it can be
pasted with Ctrl+V into the Power BI dialog.
"""
import subprocess
import sys
from pathlib import Path

from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[1]
env = dotenv_values(ROOT / ".env")
user = env.get("NEXUS_READER_USER")
password = env.get("NEXUS_READER_PASSWORD")
if not user or not password:
    sys.exit("NEXUS_READER_USER / NEXUS_READER_PASSWORD missing in .env")

subprocess.run("clip", input=password.encode("ascii"), check=True)
print(f"User name for Power BI : {user}")
print(f"Password               : copied to clipboard ({len(password)} characters) - paste with Ctrl+V")
