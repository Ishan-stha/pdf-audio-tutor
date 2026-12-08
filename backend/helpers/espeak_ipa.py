# SPDX-License-Identifier: GPL-3.0-or-later
"""French text in, IPA out: a small stand-alone program around the espeak-ng inside Piper.

Piper and espeak-ng are GPL-3.0, so this file is too, unlike the rest of the repository (MIT). The app
never imports it: app/pronounce.py runs it as a separate process, only if Piper is installed.

stdin:  a JSON list of French texts
stdout: a JSON list with the IPA of each, with espeak's stress marks and punctuation
"""
import json
import sys

from piper_tts.phonemize_espeak import EspeakPhonemizer


def main() -> None:
    texts = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    espeak = EspeakPhonemizer()
    out = [" ".join("".join(sentence) for sentence in espeak.phonemize("fr", t)) for t in texts]
    sys.stdout.buffer.write(json.dumps(out).encode("ascii"))


if __name__ == "__main__":
    main()
