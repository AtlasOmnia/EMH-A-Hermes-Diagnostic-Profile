"""Load the established redactor from the sibling break-glass collector.

Both public scripts use this module, so the sanitizer has one implementation and
continues to work when Hermes itself is not importable. Profile names are matched
as whole tokens; profile path components remain redacted.
"""

import importlib.util
import sys
from pathlib import Path


def _same_file(module, path):
    candidate = getattr(module, "__file__", None)
    if not candidate:
        return False
    try:
        return Path(candidate).resolve() == path.resolve()
    except (OSError, RuntimeError):
        return False


def _load_breakglass():
    redact_script = Path(__file__).resolve()
    candidates = (
        redact_script.with_name("breakglass_collect.py"),
        redact_script.parents[2] / "emh-rescue-media" / "scripts" / "breakglass_collect.py",
    )
    source = next((candidate for candidate in candidates if candidate.is_file()), None)
    if source is None:
        raise ImportError(
            "EMH break-glass sanitizer was not found beside emh_redact.py or at "
            "the repository-relative emh-rescue-media/scripts/breakglass_collect.py"
        )
    for module in tuple(sys.modules.values()):
        if _same_file(module, source) and callable(getattr(module, "redact", None)):
            return module

    name = "_emh_breakglass_sanitizer"
    loaded = sys.modules.get(name)
    if loaded is not None and _same_file(loaded, source):
        return loaded

    spec = importlib.util.spec_from_file_location(name, source)
    if spec is None or spec.loader is None:
        raise ImportError("EMH break-glass sanitizer could not be loaded")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(name, None)
        raise
    return module


_SANITIZER = _load_breakglass()
redact = _SANITIZER.redact
local_host_identifiers = _SANITIZER._local_host_identifiers
