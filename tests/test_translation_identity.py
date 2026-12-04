"""
Drift guard for the shared-by-copy translation module.

docker/processor/translation.py and docker/gato_brain/translation.py are
maintained byte-identical by convention (the module is "shared by copy", not
imported across service boundaries — each service ships its own copy). If they
ever drift, one service translates differently from the other and the lockstep
breaks silently.

This test converts that implicit discipline into mechanism: it fails loudly the
moment the two copies diverge. No external deps (hashlib + pathlib only), so it
collects and runs even before tests/requirements-dev.txt is installed.

LOCKSTEP RULE: when either copy changes, update BOTH and rebuild BOTH containers
(processor + gato_brain). See CLAUDE.md / MEMORY (Phase 35 translation pipeline).
"""
import hashlib
from pathlib import Path

_ROOT = Path(__file__).parent.parent
_PROCESSOR_COPY = _ROOT / "docker" / "processor" / "translation.py"
_GATO_BRAIN_COPY = _ROOT / "docker" / "gato_brain" / "translation.py"


def _md5(path: Path) -> str:
    return hashlib.md5(path.read_bytes()).hexdigest()


def test_translation_py_copies_are_byte_identical():
    """The two translation.py copies must hash identically (shared by copy)."""
    assert _PROCESSOR_COPY.exists(), f"missing: {_PROCESSOR_COPY}"
    assert _GATO_BRAIN_COPY.exists(), f"missing: {_GATO_BRAIN_COPY}"

    processor_md5 = _md5(_PROCESSOR_COPY)
    gato_brain_md5 = _md5(_GATO_BRAIN_COPY)

    assert processor_md5 == gato_brain_md5, (
        "translation.py copies have DRIFTED — they must stay byte-identical.\n"
        f"  docker/processor/translation.py:   md5={processor_md5}\n"
        f"  docker/gato_brain/translation.py:  md5={gato_brain_md5}\n"
        "LOCKSTEP RULE: when either copy changes, update BOTH and rebuild BOTH "
        "containers (processor + gato_brain)."
    )
