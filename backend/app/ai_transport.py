"""A public HTTPS-only transport with DNS pinning; never follows redirects or environment proxies."""
import ipaddress
import socket

import httpx

from .ai_config import AIConfigError


def check_public_ip(value):
    try:
        address = ipaddress.ip_address(value)
        if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
            address = address.ipv4_mapped
        if (not address.is_global or address.is_multicast or address.is_reserved or address.is_unspecified
                or isinstance(address, ipaddress.IPv6Address) and (address.sixtofour or address.teredo
                or address in ipaddress.ip_network("64:ff9b::/96"))):
            raise ValueError()
        return str(address)
    except ValueError:
        raise AIConfigError("AI 接口不能连接本机、内网或保留地址", "ai_invalid_endpoint", 400) from None


def resolve_public(host, port):
    try:
        results = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError:
        raise AIConfigError("无法解析 AI 接口地址，请检查后重试", "ai_connection_failed", 502) from None
    addresses = {check_public_ip(item[4][0]) for item in results}
    if not addresses:
        raise AIConfigError("无法解析 AI 接口地址，请检查后重试", "ai_connection_failed", 502)
    return sorted(addresses, key=lambda value: (":" in value, value))[0]


class PublicTransport(httpx.BaseTransport):
    def __init__(self, base_url):
        self.origin = httpx.URL(base_url)
        self.inner = httpx.HTTPTransport(verify=True, trust_env=False, retries=0)

    def handle_request(self, request):
        if (request.url.scheme != "https" or request.url.host != self.origin.host
                or request.url.port != self.origin.port or not request.url.path.startswith(self.origin.path)):
            raise AIConfigError("AI 接口请求地址不符合已保存配置", "ai_invalid_endpoint", 400)
        address = resolve_public(self.origin.host, self.origin.port or 443)
        headers = request.headers.copy()
        # User keys define their own project. Never inherit platform organization/project context.
        headers.pop("OpenAI-Organization", None)
        headers.pop("OpenAI-Project", None)
        headers["Host"] = self.origin.netloc.decode("ascii")
        pinned = httpx.Request(request.method, request.url.copy_with(host=address), headers=headers,
                               stream=request.stream,
                               extensions={**request.extensions, "sni_hostname": self.origin.host})
        return self.inner.handle_request(pinned)

    def close(self):
        self.inner.close()


def http_client(base_url):
    return httpx.Client(transport=PublicTransport(base_url), trust_env=False, follow_redirects=False,
                        timeout=httpx.Timeout(60, connect=15))
