import re

import pytest
from fastapi.testclient import TestClient

from fly import auth
from fly.config import Settings
from fly.web import create_app

PHRASE = "correct horse battery staple"


@pytest.fixture
def settings(tmp_path):
    return Settings(env="test", data_dir=tmp_path / "var", secure_cookies=False,
                    public_origins=("http://testserver",))


@pytest.fixture
def app(settings):
    a = create_app(settings)
    auth.write_phrase_hash(settings.phrase_file, PHRASE)
    return a


@pytest.fixture
def anon(app):
    return TestClient(app, base_url="http://testserver")


class Client:
    def __init__(self, c, csrf):
        self.c, self.csrf = c, csrf

    def get(self, path, **kw):
        return self.c.get("/fly" + path, **kw)

    def post(self, path, json=None, **kw):
        return self.c.post("/fly" + path, json=json if json is not None else {}, headers={"x-csrf-token": self.csrf},
                           **kw)


@pytest.fixture
def client(app):
    c = TestClient(app, base_url="http://testserver")
    r = c.post("/fly/enter", data={"phrase": PHRASE}, follow_redirects=False)
    assert r.status_code == 303
    page = c.get("/fly/").text
    csrf = re.search(r'name="fly-csrf" content="([^"]+)"', page).group(1)
    cl = Client(c, csrf)
    assert cl.post("/api/settings", {"nationality": "GB", "home_country": "GB"}).status_code == 200
    return cl
