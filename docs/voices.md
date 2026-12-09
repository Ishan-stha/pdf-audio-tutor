# Neural voices

The app can read with [Piper](https://github.com/OHF-Voice/piper1-gpl) voices instead of browser voices. They run
on your computer and need no account or API key. Each voice is downloaded once, when you click **Install** in
Voice settings, from the official [rhasspy/piper-voices](https://huggingface.co/rhasspy/piper-voices) repository
on Hugging Face.

## Voices

Every voice comes from a single model card at commit
[`0e65c26`](https://huggingface.co/rhasspy/piper-voices/tree/0e65c26a78e9a841beb05f417d0240aca74d38cb) of that
repository. The licence is the one the model card gives for the voice's training data.

| Voice | Language | Gender | Quality | Licence | Size | Default | Model card |
|---|---|---|---|---|---|---|---|
| Siwis | French (France) | female | medium | CC BY 4.0 | 63 MB | yes | [fr_FR-siwis-medium](https://huggingface.co/rhasspy/piper-voices/blob/0e65c26a78e9a841beb05f417d0240aca74d38cb/fr/fr_FR/siwis/medium/MODEL_CARD) |
| Gilles | French (France) | male | low (16 kHz) | CC0 | 63 MB | | [fr_FR-gilles-low](https://huggingface.co/rhasspy/piper-voices/blob/0e65c26a78e9a841beb05f417d0240aca74d38cb/fr/fr_FR/gilles/low/MODEL_CARD) |
| Jessica (UPMC) | French (France) | female | medium | CC BY-SA 4.0 | 77 MB | | [fr_FR-upmc-medium](https://huggingface.co/rhasspy/piper-voices/blob/0e65c26a78e9a841beb05f417d0240aca74d38cb/fr/fr_FR/upmc/medium/MODEL_CARD), speaker 0 |
| Pierre (UPMC) | French (France) | male | medium | CC BY-SA 4.0 | 77 MB | yes | same model, speaker 1 |
| Kathleen | English (US) | female | medium | CC0 | 63 MB | yes | [en_US-kathleen-medium](https://huggingface.co/rhasspy/piper-voices/blob/0e65c26a78e9a841beb05f417d0240aca74d38cb/en/en_US/kathleen/medium/MODEL_CARD) |
| Kristin | English (US) | female | medium | Public domain | 64 MB | | [en_US-kristin-medium](https://huggingface.co/rhasspy/piper-voices/blob/0e65c26a78e9a841beb05f417d0240aca74d38cb/en/en_US/kristin/medium/MODEL_CARD) |
| LJ Speech | English (US) | female | medium | Public domain | 64 MB | | [en_US-ljspeech-medium](https://huggingface.co/rhasspy/piper-voices/blob/0e65c26a78e9a841beb05f417d0240aca74d38cb/en/en_US/ljspeech/medium/MODEL_CARD) |
| Cori | English (UK) | female | medium | CC BY 4.0 | 63 MB | | [en_GB-cori-medium](https://huggingface.co/rhasspy/piper-voices/blob/0e65c26a78e9a841beb05f417d0240aca74d38cb/en/en_GB/cori/medium/MODEL_CARD) |
| Joe | English (US) | male | medium | CC0 | 63 MB | yes | [en_US-joe-medium](https://huggingface.co/rhasspy/piper-voices/blob/0e65c26a78e9a841beb05f417d0240aca74d38cb/en/en_US/joe/medium/MODEL_CARD) |
| Mike | English (US) | male | medium | CC0 | 63 MB | | [en_US-mike-medium](https://huggingface.co/rhasspy/piper-voices/blob/0e65c26a78e9a841beb05f417d0240aca74d38cb/en/en_US/mike/medium/MODEL_CARD) |
| Norman | English (US) | male | medium | Public domain | 64 MB | | [en_US-norman-medium](https://huggingface.co/rhasspy/piper-voices/blob/0e65c26a78e9a841beb05f417d0240aca74d38cb/en/en_US/norman/medium/MODEL_CARD) |
| John | English (US) | male | medium | Public domain | 64 MB | | [en_US-john-medium](https://huggingface.co/rhasspy/piper-voices/blob/0e65c26a78e9a841beb05f417d0240aca74d38cb/en/en_US/john/medium/MODEL_CARD) |

Notes:

- The defaults use permissive licences: public domain, CC0, CC BY or, for Pierre, CC BY-SA. CC BY 4.0 voices (Siwis,
  Cori) ask for credit to the dataset's authors if you publish audio made with them. Jessica and Pierre (UPMC) are
  CC BY-SA 4.0 (share-alike) too. Pierre is the default French male voice because the only other medium-quality one,
  `tom`, is AGPL.
- Gilles (CC0) was the default French male voice until December 2026. It is trained at 16 kHz, its phoneme table has
  no nasal mark, so *bientôt* loses its nasal vowel, and it stretches short lines: *À bientôt !* took 2.3 to 5.7
  seconds instead of about one. It is still offered for those who chose it.
- The gender comes from the model card or the dataset (Nabu Casa's [voice-datasets](https://github.com/OHF-Voice/voice-datasets)
  for Joe, Mike and Kathleen, all CC0).
- Not offered, because of their licences: `fr_FR-tom` (AGPL), `en_US-ryan` and `en_US-hfc_*` (non-commercial),
  `en_GB-alan` (all rights reserved), `en_US-lessac` (Blizzard Challenge licence).

## How downloads are checked

- Only URLs under `https://huggingface.co/rhasspy/piper-voices/resolve/<pinned commit>/` are fetched.
- Each file must have exactly the size listed in `backend/app/tts.py`, and the right hash: SHA-256 (the Git LFS id)
  for the `.onnx` model, the git blob id for its `.onnx.json` config. Anything else is deleted and reported.
- Files go to `backend/data/tts/voices/` (or `$PDF_AUDIO_DATA/tts/voices/`), which git ignores.

## Settings

| Variable | Default | Meaning |
|---|---|---|
| `PDF_AUDIO_TTS_CACHE_MB` | 500 | Size cap of the audio cache. The least recently used lines are deleted first. |
| `PDF_AUDIO_TTS_WORKERS` | 4 | Voices kept loaded at once (one Piper process each, about 210 MB of memory). |
| `PDF_AUDIO_TTS_PARALLEL` | 1 | Lines synthesized at the same time. Each Piper process already uses every CPU core, so 1 is fastest. |
| `PDF_AUDIO_EXPORT_MAX_PAGES` | 30 | Largest page range for one MP3 export. |
| `PDF_AUDIO_PIPER` | | Path to a `piper` executable, for example one installed in another Python. |

## Speed

On an Intel Core Ultra 9 185H laptop CPU, one Piper voice reads 8 to 14 seconds of speech per second of compute,
depending on load. Loading a voice the first time takes about 3 seconds. The sample lesson (pages 1-3, 107 s of
speech in 58 lines) exports in 23 s with an empty cache and four voices to load, and in 0.6 s from the cache.

## Audio format

The server sends WAV (16-bit mono, 22 kHz; 16 kHz for Gilles). The server runs on the same computer as the browser,
so file size hardly matters (about 44 kB per second of speech) while latency does, and WAV needs no encoder. The
cache keeps the same audio, so the MP3 export joins cached lines without decoding anything. Speed is applied in the
browser (`playbackRate`, pitch preserved), so one cached line serves every speed.
