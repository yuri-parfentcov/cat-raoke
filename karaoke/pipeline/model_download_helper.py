"""Standalone helper, executed with UltraSinger's Python (it has faster-whisper and whisperx): download a model ahead
of the first song (Настройки → Модели → Скачать заранее) into the cache the processing will look in.

usage: python model_download_helper.py whisper <size>       (small, medium, large-v3…)
       python model_download_helper.py align <language>     (ru, en, de…: whisperx's alignment model for it)
"""
import sys


def main() -> int:
    kind, name = sys.argv[1], sys.argv[2]
    if kind == "whisper":
        from faster_whisper.utils import download_model

        print("Whisper:", download_model(name), flush=True)
    elif kind == "align":
        import whisperx

        whisperx.load_align_model(language_code=name, device="cpu")
        print("alignment model ready:", name, flush=True)
    else:
        print("unknown kind:", kind, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
