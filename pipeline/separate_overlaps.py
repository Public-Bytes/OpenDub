"""SpeechBrain SepFormer compatibility adapter used by the overlap-recovery stage.

Importing this module patches two SpeechBrain 1.0.3 / Hugging Face Hub
incompatibilities and re-exports ``SepformerSeparation``.
"""

import huggingface_hub
import torchaudio

if not hasattr(torchaudio, "list_audio_backends"):
    torchaudio.list_audio_backends = lambda: ["soundfile"]

# SpeechBrain 1.0.3 uses Hugging Face Hub's pre-1.0 argument name.
_download = huggingface_hub.hf_hub_download


def _compatible_download(**kwargs):
    kwargs["token"] = kwargs.pop("use_auth_token", None)
    kwargs.pop("local_dir_use_symlinks", None)
    kwargs.pop("force_filename", None)
    return _download(**kwargs)


huggingface_hub.hf_hub_download = _compatible_download
import speechbrain.inference.interfaces as interfaces  # noqa: E402

_fetch = interfaces.fetch


def _compatible_fetch(**kwargs):
    if kwargs.get("filename") == "custom.py":
        raise ValueError("Optional custom.py is not present")
    return _fetch(**kwargs)


interfaces.fetch = _compatible_fetch
from speechbrain.inference.separation import SepformerSeparation  # noqa: E402,F401

__all__ = ["SepformerSeparation"]
