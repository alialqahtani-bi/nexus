"""Undo Notepad's Markdown escaping in README.md and verify the result."""
import hashlib
import re
from pathlib import Path

EXPECTED = "b5d1968b16ca"
path = Path(__file__).resolve().parents[1] / "README.md"

text = path.read_text(encoding="utf-8-sig")
text = "\n".join(text.splitlines()) + "\n"
text = text.replace("&#x20;", " ").replace("\\\\", "\x00")
text = re.sub(r"\\([!-/:-@\[-`{-~])", r"\1", text)
text = text.replace("\x00", "\\")

digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
path.write_text(text, encoding="utf-8", newline="\n")
print("lines:", len(text.splitlines()), "| hash:", digest)
print("MATCHES ORIGINAL" if digest == EXPECTED else "DIFFERENT - send a screenshot")