"""Only load model weights from official Hugging Face repos.

Every model the app downloads is listed here. A repo that isn't on the list
(for example, set through an environment variable) is refused before any
download happens.

Formats: none of these official repos publish safetensors for the format we
need. Kokoro ships a PyTorch ``.pth`` that the library loads with
``torch.load(weights_only=True)`` (no pickled code can run); Whisper is a
CTranslate2 ``model.bin`` and RMBG is ONNX, neither of which executes code
when loaded.
"""
from __future__ import annotations

OFFICIAL_REPOS = {
    "hexgrad/Kokoro-82M": "Kokoro TTS voice (Apache-2.0)",
    "Systran/faster-whisper-small": "faster-whisper small, for caption timings (MIT)",
    "briaai/RMBG-1.4": "BRIA background removal (non-commercial licence)",
}


class UnofficialModelRepo(RuntimeError):
    pass


def check_repo(repo_id: str) -> str:
    """Return ``repo_id`` if it's an approved official repo, else raise."""
    if repo_id not in OFFICIAL_REPOS:
        raise UnofficialModelRepo(
            f"Refusing to download model weights from '{repo_id}': only official repos are allowed "
            f"({', '.join(sorted(OFFICIAL_REPOS))}).")
    return repo_id
