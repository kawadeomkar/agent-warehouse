"""X25's scrubber: standard input to standard output with no address but loopback's and the documentation ranges', no
hardware address, key or fingerprint, and the words of <words file> (one "word name" a line: the runner's account, its
home, its host name) replaced by their names: scrub.py <words file>."""

import os
import re
import sys

text = sys.stdin.read()
words = sys.argv[1] if len(sys.argv) > 1 else ""
if words and os.path.exists(words):
    with open(words) as f:
        pairs = [line.split(" ", 1) for line in f.read().splitlines() if " " in line]
    for word, name in sorted(pairs, key=lambda pair: -len(pair[0])):
        if word:
            text = text.replace(word, name)
text = re.sub(
    r"\b(?!127\.|0\.0\.0\.0|255\.|203\.0\.113\.|192\.0\.2\.|198\.51\.100\.)\d{1,3}(?:\.\d{1,3}){3}\b", "<address>", text
)
text = re.sub(r"\b(?:[0-9A-F]{2}:){15,}[0-9A-F]{2}\b", "<fingerprint>", text)
text = re.sub(r"\b(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}\b", "<mac>", text)
text = re.sub(r"\bAAAA[A-Za-z0-9+/=%]{20,}", "<key>", text)
text = re.sub(r"SHA256:[A-Za-z0-9+/=]{20,}", "SHA256:<fingerprint>", text)
text = re.sub(r"AGE-SECRET-KEY-[A-Z0-9]+", "<age key>", text)
sys.stdout.write(text)
