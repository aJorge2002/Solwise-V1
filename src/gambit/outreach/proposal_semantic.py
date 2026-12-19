"""Local semantic ranking for proposal matching (2026-12-19): a ranking signal only, never an eligibility decision.

What is compared: a request's own words (its title first, then the buyer's quoted scope and project wording) against
the signed-in owner's approved sender facts, which include résumé excerpts the owner approved (``Capabilities``
holds nothing else: no raw résumé, pending or rejected excerpt, other owner or account data). Nothing is stored:
every search encodes the current approved facts again, so a changed or removed fact counts at once and there is no
owner embedding to delete.

The model is ``sentence-transformers/all-MiniLM-L6-v2`` pinned to one revision (Apache-2.0, 22.7M parameters, 384
dimensions, English, about 91 MB, CPU). It is put on this computer only by ``python scripts/setup_semantic_model.py``
(``setup_model`` below), which downloads that revision's files and checks the weights' sha256. Loading reads only that
local folder: offline, no remote code, never a download during an import, a page load, a test or a search.

Bounds: at most ``MAX_FACTS`` facts of ``MAX_FACT_CHARS`` characters, ``MAX_CANDIDATES`` requests per search of
``MAX_REQUEST_CHARS`` characters, batches of ``BATCH_SIZE``. The model itself reads the first ``MAX_SEQ_LENGTH`` word
pieces of each text (about 180 English words), so a request's title and opening scope always count and a long
posting's later text does not: that is why the title is put first. Similarities are cosine values between -1 and 1,
used to order results; they are not probabilities and say nothing about competence or eligibility.

When the model is missing, sentence-transformers is not installed, ``GAMBIT_SEMANTIC=off`` is set, or encoding fails,
``proposal_match`` ranks by shared words alone and says so: semantic ranking is never claimed when it did not run.
"""

from __future__ import annotations

import hashlib
import math
import os
import threading
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

__all__ = ["BATCH_SIZE", "Encoder", "KEEP_SIMILARITY", "MAX_CANDIDATES", "MAX_FACTS", "MAX_FACT_CHARS",
           "MAX_REQUEST_CHARS", "MAX_SEQ_LENGTH", "MODEL_ID", "MODEL_REVISION", "MODEL_SHA256", "SUPPORT_SIMILARITY",
           "clip", "local_encoder", "model_dir", "setup_model", "similarities"]

MODEL_ID = "sentence-transformers/all-MiniLM-L6-v2"
MODEL_REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"     # checked 2026-12-19 on the Hub (last modified 2026-06-01)
MODEL_SHA256 = "53aa51172d142c89d9012cce15ae4d6cc0ca6895895114379cacb4fab128d9db"   # model.safetensors at that revision
MODEL_FILES = ("config.json", "config_sentence_transformers.json", "modules.json", "sentence_bert_config.json",
               "special_tokens_map.json", "tokenizer.json", "tokenizer_config.json", "vocab.txt", "model.safetensors",
               "1_Pooling/config.json")
MAX_FACTS = 50
MAX_FACT_CHARS = 500
MAX_CANDIDATES = 200
MAX_REQUEST_CHARS = 1200
MAX_SEQ_LENGTH = 256
BATCH_SIZE = 16
SUPPORT_SIMILARITY = 0.40   # an approved fact is shown as supporting a request from this similarity up
KEEP_SIMILARITY = 0.45      # a request sharing no words with the approved facts is kept only from this similarity up

Encoder = Callable[[list[str]], Sequence[Sequence[float]]]   # texts -> unit-length vectors, one per text
_lock = threading.Lock()
_loaded: dict[str, Any] = {}   # at most one model, by folder: reused across searches in this process


def model_dir(data_dir: str | Path) -> Path:
    """Where the pinned model lives for the app whose data folder is ``data_dir``."""
    return Path(data_dir) / "models" / "all-MiniLM-L6-v2" / MODEL_REVISION


MODEL_ROOT_ENV = "GAMBIT_SEMANTIC_MODEL_ROOT"


def app_model_dir(data_dir: str | Path) -> Path:
    """The model folder the app reads (2026-12-19, deployment): ``model_dir`` of ``GAMBIT_SEMANTIC_MODEL_ROOT`` when it
    is set (the production image sets up the model at build time, outside the mounted data volume, which would hide
    it), else of the app's data folder."""
    root = os.environ.get(MODEL_ROOT_ENV, "").strip()
    return model_dir(root or data_dir)


def clip(text: str, limit: int) -> str:
    """``text`` with spaces tidied, cut at a word boundary to ``limit`` characters (the original is never changed)."""
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    cut = text[:limit]
    return cut[:cut.rfind(" ")] if " " in cut else cut


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def local_encoder(folder: str | Path) -> tuple[Encoder | None, str]:
    """(encoder, "") when the pinned model is set up in ``folder``; else (None, why not), so the caller falls back."""
    if os.environ.get("GAMBIT_SEMANTIC", "").strip().lower() in ("0", "off", "false", "no"):
        return None, "semantic ranking is turned off on this computer (GAMBIT_SEMANTIC)"
    folder = Path(folder)
    weights = folder / "model.safetensors"
    if not weights.is_file():
        return None, "the semantic model is not set up on this computer (run python scripts/setup_semantic_model.py)"
    key = str(folder.resolve())
    with _lock:
        model = _loaded.get(key)
        if model is None:
            os.environ.setdefault("HF_HUB_OFFLINE", "1")          # never reach the Hub while loading or encoding
            os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
            os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
            if _sha256(weights) != MODEL_SHA256:
                return None, "the semantic model's files do not match the pinned revision (set it up again)"
            try:
                from sentence_transformers import SentenceTransformer
            except ImportError:
                return None, "sentence-transformers is not installed"
            try:
                model = SentenceTransformer(str(folder), device="cpu", trust_remote_code=False, local_files_only=True)
            except Exception as error:   # a broken install never stops a search
                return None, f"the semantic model could not be loaded ({type(error).__name__})"
            model.max_seq_length = MAX_SEQ_LENGTH
            _loaded.clear()
            _loaded[key] = model

    def encode(texts: list[str]) -> Sequence[Sequence[float]]:
        return model.encode(texts, batch_size=BATCH_SIZE, normalize_embeddings=True, convert_to_numpy=True,
                            show_progress_bar=False).tolist()
    return encode, ""


def similarities(encode: Encoder, facts: Sequence[str], requests: Sequence[str]) -> list[list[float]]:
    """Cosine similarity of every request (rows) with every fact (columns). Raises ValueError on a malformed result,
    so a broken encoder is reported and ranking falls back, never half-applied."""
    if not facts or not requests:
        return [[] for _ in requests]
    texts = [clip(f, MAX_FACT_CHARS) for f in facts] + [clip(r, MAX_REQUEST_CHARS) for r in requests]
    vectors = [list(map(float, v)) for v in encode(texts)]
    if len(vectors) != len(texts) or not vectors or any(len(v) != len(vectors[0]) or not v for v in vectors):
        raise ValueError("the encoder returned the wrong number or shape of vectors")
    if not all(math.isfinite(x) for v in vectors for x in v):
        raise ValueError("the encoder returned a value that is not a number")
    fact_vecs, request_vecs = vectors[:len(facts)], vectors[len(facts):]
    return [[round(sum(a * b for a, b in zip(r, f)), 4) for f in fact_vecs] for r in request_vecs]


def setup_model(data_dir: str | Path) -> Path:
    """Download the pinned revision's files into ``model_dir(data_dir)`` and check the weights (the explicit setup
    step; nothing else downloads). Raises RuntimeError when the files do not match."""
    from huggingface_hub import hf_hub_download
    target = model_dir(data_dir)
    target.mkdir(parents=True, exist_ok=True)
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    for name in MODEL_FILES:
        hf_hub_download(MODEL_ID, name, revision=MODEL_REVISION, local_dir=str(target))
    if _sha256(target / "model.safetensors") != MODEL_SHA256:
        raise RuntimeError("the downloaded weights do not match the pinned revision")
    return target


# 2026-12-19 (deployment): the readiness check. /healthz stays a no-detail check of the database (it must not fail
# the container while the model loads), so after a deploy run, inside the container:
#     python -m gambit.outreach.proposal_semantic --check
# It reads the model exactly as a search does (offline, the same folder) and ranks three fictional sentences; it
# prints "semantic ranking ready" (exit 0) or the reason it is not, which is the reason searches would give (exit 1).
CHECK_SENTENCES = ("A new website for a community nonprofit", "Redesigning the site of a local charity",
                   "Wholesale prices for frozen fish")


def readiness(folder: str | Path) -> tuple[bool, str]:
    """(True, "semantic ranking ready ...") when the model in ``folder`` loads and ranks by meaning, else (False, why)."""
    import time
    started = time.monotonic()
    encoder, why = local_encoder(folder)
    if encoder is None:
        return False, f"semantic ranking not ready: {why}"
    try:
        (close, far), = similarities(encoder, CHECK_SENTENCES[1:], CHECK_SENTENCES[:1])
    except Exception as error:   # a model that loads but cannot encode is not ready either
        return False, f"semantic ranking not ready: the model could not rank ({type(error).__name__})"
    if not close > far:
        return False, f"semantic ranking not ready: the model ranked by meaning wrongly ({close} <= {far})"
    return True, f"semantic ranking ready ({time.monotonic() - started:.1f} s, model {MODEL_REVISION[:7]})"


def _main(argv: Sequence[str] | None = None) -> int:
    import argparse
    parser = argparse.ArgumentParser(description="Check that local semantic ranking is ready (no network use).")
    parser.add_argument("--check", action="store_true", required=True)
    from gambit.db.connection import default_db_path   # the app's own data folder
    parser.add_argument("--data-dir", default=str(default_db_path().parent),
                        help="the app's data folder (ignored when GAMBIT_SEMANTIC_MODEL_ROOT is set, as in the image)")
    args = parser.parse_args(argv)
    ok, message = readiness(app_model_dir(args.data_dir))
    print(message)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(_main())
