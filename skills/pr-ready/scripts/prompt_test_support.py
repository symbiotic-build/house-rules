from pathlib import Path
import hashlib
import io
import json
import os
import shutil
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import prompt


SCRIPT = Path(__file__).with_name("prompt.py")
ROOT = SCRIPT.parents[3]



def repository_markdown():
    """Read candidate Markdown paths without traversing ignored test scratch."""
    if (ROOT / ".git").exists():
        inventory = subprocess.run(["git", "-C", str(ROOT), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                                   stdin=subprocess.DEVNULL, capture_output=True, check=True).stdout
        return [ROOT / os.fsdecode(path) for path in inventory.split(b"\0") if path.endswith(b".md")]
    ignored = {".git", ".tmp", "__pycache__", ".debug-session", "custom", "node_modules", "target", ".venv"}
    paths = []
    for current, dirs, files in os.walk(ROOT):
        dirs[:] = sorted(name for name in dirs if name not in ignored)
        for name in sorted(files):
            if name.endswith(".md"):
                paths.append(Path(current) / name)
    return paths

def invoke_prompt(arguments, root, data=b""):
    """Exercise the same entry point without starting another interpreter."""
    stdin = io.TextIOWrapper(io.BytesIO(data), encoding="utf-8")
    output = io.BytesIO()
    stdout = io.TextIOWrapper(output, encoding="utf-8")
    stderr = io.StringIO()
    with patch.object(prompt, "ROOT", root), patch.object(sys, "stdin", stdin), \
            patch.object(sys, "stdout", stdout), patch.object(sys, "stderr", stderr):
        status = prompt.main(list(map(str, arguments)))
        stdout.flush()
    return subprocess.CompletedProcess(arguments, status, output.getvalue(), stderr.getvalue().encode())


