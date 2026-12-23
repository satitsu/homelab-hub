"""Small JSON-over-HTTP client shared by the virtualization sources."""
import json
import ssl
import urllib.error
import urllib.parse
import urllib.request


class HttpError(RuntimeError):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class LoginRejected(RuntimeError):
    """The account or password was refused. Not retried, so the server does not block us."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # Following a redirect would hand the token to another address (and turn POST into GET).
    def redirect_request(self, *args, **kwargs):
        return None


_REASONS = {401: "clave o token no válido", 403: "sin permiso", 404: "no existe esa ruta: revisa la URL"}


class Client:
    def __init__(self, base_url: str, headers: dict | None = None, verify_tls: bool = False, timeout: float = 10.0):
        base_url = base_url.strip()
        if "://" not in base_url:
            raise RuntimeError("la URL tiene que empezar por http:// o https://")
        self.base = base_url.rstrip("/")
        self.host = urllib.parse.urlsplit(self.base).hostname
        self.headers = {"Accept": "application/json", **(headers or {})}
        self.timeout = timeout
        ctx = ssl.create_default_context()
        if not verify_tls:
            ctx.check_hostname = False
            ctx.verify_mode = ssl.CERT_NONE
        # The sources are on the LAN: never go through a proxy from the environment.
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=ctx), _NoRedirect())

    def request(self, path: str, form: dict | None = None, body=None):
        headers, data = dict(self.headers), None
        if form is not None:
            data = urllib.parse.urlencode(form).encode()
        elif body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(self.base + path, data=data, headers=headers)
        try:
            with self._opener.open(req, timeout=self.timeout) as resp:
                raw = resp.read()
        except urllib.error.HTTPError as exc:
            if 300 <= exc.code < 400:
                target = urllib.parse.urlsplit(exc.headers.get("Location") or "")
                raise HttpError(exc.code, f"redirige a {target.scheme}://{target.netloc}: pon esa URL") from None
            detail = _REASONS.get(exc.code) or exc.reason
            raise HttpError(exc.code, f"HTTP {exc.code}: {detail}") from None
        except urllib.error.URLError as exc:
            raise RuntimeError(f"no responde {self.base}: {exc.reason}") from None
        except TimeoutError:
            raise RuntimeError(f"no responde {self.base}: tiempo agotado") from None
        try:
            return json.loads(raw)
        except ValueError:
            raise RuntimeError(f"{self.base} no responde como se esperaba: revisa la URL y el puerto") from None

    def get(self, path: str):
        return self.request(path)
