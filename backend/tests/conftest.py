import pytest

try:
    import httpx2
except ModuleNotFoundError:
    httpx2 = None
else:
    _set_cookie = httpx2.Cookies.set

    def _replace_cookie(self, name, value, domain="", path="/"):
        # LangGraph pulls in httpx2, and Starlette's TestClient prefers it.
        # httpx2 keeps the old session cookie beside the new one.
        for cookie in list(self.jar):
            if cookie.name == name:
                self.jar.clear(cookie.domain, cookie.path, cookie.name)
        return _set_cookie(self, name, value, domain, path)

    httpx2.Cookies.set = _replace_cookie


@pytest.fixture(autouse=True)
def local_data(monkeypatch, tmp_path):
    monkeypatch.setenv("APP_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("ACCESS_MODE", "local")
    return tmp_path
