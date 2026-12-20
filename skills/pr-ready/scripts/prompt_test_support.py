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
