"""Supported audio file formats shared by file and speech inputs."""

from libs.collection_utils import convert_to_lower_and_upper_set

AUDIO_EXTENSIONS = frozenset(convert_to_lower_and_upper_set(frozenset(("mp3", "m4a", "wav", "amr", "mpga"))))

# Ordered for consistent descriptions in the public speech upload contract.
AUDIO_MIME_TYPES = (
    "audio/mpeg",
    "audio/mp3",
    "audio/mpga",
    "audio/mp4",
    "audio/m4a",
    "audio/x-m4a",
    "audio/wav",
    "audio/x-wav",
    "audio/wave",
    "audio/vnd.wave",
    "audio/amr",
)
