import pytest

from app.matching.normalize import normalize


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Shawarma", "shawarma"),
        ("  Chicken   SHAWARMA wrap ", "chicken shawarma wrap"),
        ("Ma'amoul", "maamoul"),
        ("ma\u2019amoul", "maamoul"),
        ("lahm bil-basal", "lahm bil basal"),
        ("Oil, olive, salad or cooking", "oil olive salad or cooking"),
        ("Crème brûlée", "creme brulee"),
        ("man2oushe zaatar", "man2oushe zaatar"),  # Arabizi digits stay
        ("3 ars falefel", "3 ars falefel"),
        ("كِبَّة", "كبه"),  # diacritics removed, ة -> ه
        ("كبه", "كبه"),
        ("أرز", "ارز"),
        ("إبريق", "ابريق"),
        ("آيس كريم", "ايس كريم"),
        ("مؤونة", "موونه"),  # ؤ -> و
        ("شاورما دجاج", "شاورما دجاج"),
        ("حلوى", "حلوي"),  # ى -> ي
        ("منـــقوشة", "منقوشه"),  # tatweel
        ("٢ منقوشة", "2 منقوشه"),  # Arabic-Indic digit
        ("tabbouleh!!", "tabbouleh"),
        ("", ""),
    ],
)
def test_normalize(raw, expected):
    assert normalize(raw) == expected


@pytest.mark.parametrize("raw", ["Ma'amoul, dates", "كِبَّة نيّة", "Kibbeh  BIL-sanieh"])
def test_idempotent(raw):
    assert normalize(normalize(raw)) == normalize(raw)


def test_embedding_service_normalizes():
    """Seed, chat and admin all embed through the service, so it must normalize."""
    import numpy as np

    from app.services.embedding import EmbeddingService

    seen = []

    class FakeModel:
        def encode(self, texts, **kwargs):
            seen.append(texts)
            n = 1 if isinstance(texts, str) else len(texts)
            out = np.zeros((n, 3))
            return out[0] if isinstance(texts, str) else out

    svc = object.__new__(EmbeddingService)
    svc._model = FakeModel()
    svc.encode("Chicken SHAWARMA")
    svc.encode_batch(["Ma'amoul", "كِبَّة"])
    assert seen == ["chicken shawarma", ["maamoul", "كبه"]]
