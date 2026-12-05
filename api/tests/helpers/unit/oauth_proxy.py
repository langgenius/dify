from services.plugin.oauth_service import OAuthProxyService


class ProxyCache:
    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def set(self, key: str, value: str, *, ex: int, nx: bool) -> bool:
        assert nx
        assert ex == OAuthProxyService.__MAX_AGE__
        if key in self.values:
            return False
        self.values[key] = value
        return True

    def get(self, key: str) -> str | None:
        return self.values.get(key)

    def setex(self, key: str, ttl: int, value: str) -> None:
        assert ttl == OAuthProxyService.__MAX_AGE__
        self.values[key] = value

    def getdel(self, key: str) -> str | None:
        return self.values.pop(key, None)
