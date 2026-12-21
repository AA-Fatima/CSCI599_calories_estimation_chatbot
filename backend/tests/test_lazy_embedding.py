"""Review item 14: importing the app must not load the embedding model."""

import subprocess
import sys
import textwrap


def test_importing_app_does_not_load_model():
    # Fresh interpreter: other tests in this process may already have loaded the model.
    code = textwrap.dedent(
        """
        import sys
        import app.main  # noqa: F401
        from app.services.embedding import embedding_service
        print(embedding_service.loaded, "sentence_transformers" in sys.modules,
              "torch" in sys.modules)
        """
    )
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, timeout=120, check=True
    )
    assert out.stdout.split() == ["False", "False", "False"]


def test_model_loads_once_on_first_encode(monkeypatch):
    import numpy as np
    import sentence_transformers

    from app.services.embedding import EmbeddingService

    created = []

    class FakeST:
        def __init__(self, name):
            created.append(name)

        def encode(self, text, **kwargs):
            return np.zeros(3)

    monkeypatch.setattr(sentence_transformers, "SentenceTransformer", FakeST)
    svc = EmbeddingService("some-model")
    assert not svc.loaded and created == []
    svc.encode("kebbe")
    svc.encode("tabbouleh")
    assert svc.loaded and created == ["some-model"]
