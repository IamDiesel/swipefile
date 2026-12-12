import pytest

from brainmanager.ai import AIRouter, CloudNotAllowed, DataClass


class Fake:
    def __init__(self, name, is_cloud):
        self.name, self.is_cloud = name, is_cloud

    def available(self):
        return True

    def chat(self, prompt, *, system=None):
        return f"{self.name}:{prompt}"

    def extract(self, text, schema, *, instruction):
        return {"von": self.name}

    def embed(self, texts):
        return [[float(len(t))] for t in texts]


@pytest.fixture
def router():
    return AIRouter(local=Fake("lokal", False), cloud=Fake("cloud", True))


def test_default_is_local(router):
    assert router.pick(DataClass.CLOUD_OK).name == "lokal"


def test_switch_to_cloud(router):
    router.switch("cloud")
    assert router.pick(DataClass.CLOUD_OK).name == "cloud"


def test_local_only_overrides_switch(router):
    router.switch("cloud")
    assert router.pick(DataClass.LOCAL_ONLY).name == "lokal"


def test_local_only_refuses_explicit_cloud(router):
    with pytest.raises(CloudNotAllowed):
        router.pick(DataClass.LOCAL_ONLY, prefer="cloud")


def test_cloud_ask_needs_approval(router):
    router.switch("cloud")
    assert router.pick(DataClass.CLOUD_ASK).name == "lokal"
    assert router.pick(DataClass.CLOUD_ASK, cloud_approved=True).name == "cloud"
    with pytest.raises(CloudNotAllowed):
        router.pick(DataClass.CLOUD_ASK, prefer="cloud")


def test_no_cloud_configured_falls_back():
    router = AIRouter(local=Fake("lokal", False), cloud=None, mode="cloud")
    assert router.pick(DataClass.CLOUD_OK).name == "lokal"


def test_embed_always_local(router):
    router.switch("cloud")
    assert router.embed(["abc"]) == [[3.0]]


def test_journal_records_source(router):
    router.chat("hallo", data_class=DataClass.LOCAL_ONLY, source="briefe/42")
    assert router.journal[-1].provider == "lokal"
    assert router.journal[-1].source == "briefe/42"


def test_unknown_mode_rejected(router):
    with pytest.raises(ValueError):
        router.switch("mond")
