"""Standalone helper, executed with UltraSinger's Python (it has faster-whisper):
detect the vocal language by voting over the 3 LOUDEST 30-s windows of the track (intros are often
silent, and a single window on singing is unreliable).

usage: python lang_detect_helper.py <vocals.wav> [model_size]
→ prints JSON {"language": "ru", "probability": 0.53, "top": [["ru", 0.53], ["be", 0.06], ...], "windows": [76, 111, 211]}
"""
import json
import sys

import numpy as np


def loudest_windows(audio: np.ndarray, sr: int, win_s: int = 30, n: int = 3) -> list[int]:
    sec = len(audio) // sr
    if sec <= win_s:
        return [0]
    rms = np.array([np.sqrt(np.mean(audio[i * sr:(i + 1) * sr] ** 2)) for i in range(sec)])
    energy = np.convolve(rms, np.ones(win_s) / win_s, mode="valid")
    starts: list[int] = []
    for s in np.argsort(energy)[::-1]:
        if all(abs(int(s) - x) >= win_s for x in starts):
            starts.append(int(s))
        if len(starts) == n:
            break
    return sorted(starts)


def main() -> int:
    path = sys.argv[1]
    size = sys.argv[2] if len(sys.argv) > 2 else "small"
    from faster_whisper import WhisperModel
    from faster_whisper.audio import decode_audio

    sr = 16000
    audio = decode_audio(path, sampling_rate=sr)
    starts = loudest_windows(audio, sr)
    model = WhisperModel(size, device="cpu", compute_type="int8")
    total: dict[str, float] = {}
    for s in starts:
        window = audio[s * sr:(s + 30) * sr]
        lang, prob, all_probs = model.detect_language(audio=window)
        items = all_probs.items() if isinstance(all_probs, dict) else all_probs
        for lang_code, p in items:
            total[lang_code] = total.get(lang_code, 0.0) + float(p)
    n = len(starts)
    ranked = sorted(((lang_code, round(p / n, 3)) for lang_code, p in total.items()), key=lambda kv: -kv[1])
    best = ranked[0]
    print(json.dumps({"language": best[0], "probability": best[1], "top": ranked[:3], "windows": starts}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
