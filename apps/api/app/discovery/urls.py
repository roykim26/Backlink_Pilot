from __future__ import annotations

import ipaddress
import re
import unicodedata
from dataclasses import dataclass, field
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

ALLOWED_SCHEMES = {"http", "https"}
DEFAULT_PORTS = {"http": 80, "https": 443}
MAX_URL_LENGTH = 4096
LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")

# 已知跟踪参数：只在规范化副本中移除，原始 URL 始终保留
TRACKING_PARAMS = {
    "gclid", "fbclid", "msclkid", "dclid", "yclid", "twclid", "igshid",
    "mc_cid", "mc_eid", "_ga", "_gl", "spm", "mkt_tok",
}
TRACKING_PREFIXES = ("utm_",)

BLOCKED_HOSTS = {
    "localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback",
    "metadata.google.internal", "metadata.goog", "instance-data",
    "metadata", "kubernetes.default.svc",
}
BLOCKED_HOST_SUFFIXES = (
    ".localhost", ".local", ".internal", ".home.arpa", ".lan", ".intranet", ".corp",
)
# 常见云 metadata 地址（部分不在 Python 的 is_global=False 范围里）
BLOCKED_IPS = {
    "169.254.169.254", "169.254.170.2", "100.100.100.200", "168.63.129.16",
    "fd00:ec2::254", "fd00:ec2::23",
}
# 只用小型后缀表处理最常见的多级公共后缀；完整 PSL 留待后续版本
MULTI_LABEL_SUFFIXES = {
    "co.jp", "ne.jp", "or.jp", "ac.jp", "go.jp", "ed.jp", "gr.jp", "lg.jp",
    "com.au", "net.au", "org.au", "edu.au", "gov.au",
    "co.uk", "org.uk", "ac.uk", "gov.uk", "me.uk",
    "com.cn", "net.cn", "org.cn", "gov.cn", "edu.cn",
    "co.kr", "or.kr", "go.kr", "ac.kr",
    "com.tw", "org.tw", "com.hk", "com.sg", "co.nz", "co.in",
    "com.br", "com.mx", "co.za", "com.tr", "com.vn", "co.th",
    "com.ph", "com.my", "co.id", "com.ar", "com.co",
}


class UrlError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True)
class ParsedUrl:
    raw_url: str
    scheme: str
    host: str            # 规范化 ASCII 主机名（IP 则为压缩形式）
    display_host: str    # 展示主机名（IDN 保留 Unicode）
    host_for_netloc: str # IPv6 带方括号
    registrable_domain: str
    port: int
    is_ip: bool
    path: str
    query: str


@dataclass(frozen=True)
class NormalizedUrl:
    raw_url: str
    normalized_url: str
    display_url: str
    scheme: str
    host: str
    display_host: str
    registrable_domain: str
    port: int
    path: str
    query: str
    removed_tracking_params: tuple[str, ...] = field(default_factory=tuple)


def is_public_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        if not is_public_ip(ip.ipv4_mapped):
            return False
    if str(ip) in BLOCKED_IPS:
        return False
    if (
        ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
        or ip.is_reserved or ip.is_unspecified
    ):
        return False
    return bool(ip.is_global)


def registrable_domain(host: str) -> str:
    """Return eTLD+1 using a small public-suffix table (IP 原样返回)."""
    try:
        ipaddress.ip_address(host)
        return host
    except ValueError:
        pass
    labels = host.split(".")
    if len(labels) <= 2:
        return host
    last_two = ".".join(labels[-2:])
    if last_two in MULTI_LABEL_SUFFIXES and len(labels) >= 3:
        return ".".join(labels[-3:])
    return last_two


def _parse_authority(raw_url: str):
    if not isinstance(raw_url, str):
        raise UrlError("INVALID_URL", "URL 必须是字符串")
    cleaned = raw_url.strip()
    if not cleaned:
        raise UrlError("EMPTY_URL", "URL 为空")
    if len(cleaned) > MAX_URL_LENGTH:
        raise UrlError("URL_TOO_LONG", "URL 超过最大长度限制")
    if any(ord(ch) <= 0x20 or ord(ch) == 0x7F for ch in cleaned):
        raise UrlError("INVALID_URL", "URL 包含空白或控制字符")
    try:
        parts = urlsplit(cleaned)
    except ValueError as exc:
        raise UrlError("INVALID_URL", "URL 格式不正确") from exc
    scheme = parts.scheme.lower()
    if scheme not in ALLOWED_SCHEMES:
        raise UrlError("UNSUPPORTED_SCHEME", "只接受 http/https 协议的 URL")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise UrlError("USERINFO_NOT_ALLOWED", "URL 不允许包含用户名或密码")
    host_raw = parts.hostname
    if not host_raw:
        raise UrlError("MISSING_HOST", "URL 缺少主机名")
    try:
        port = parts.port
    except ValueError as exc:
        raise UrlError("INVALID_PORT", "URL 端口不合法") from exc
    if port is not None and not 1 <= port <= 65535:
        raise UrlError("INVALID_PORT", "URL 端口超出范围")
    return cleaned, parts, scheme, host_raw, port


def parse_safe_url(raw_url: str) -> ParsedUrl:
    """Validate syntax + static SSRF rules without normalizing path/query."""
    cleaned, parts, scheme, host_raw, port = _parse_authority(raw_url)
    host_candidate = host_raw.strip("[]").rstrip(".")
    if not host_candidate:
        raise UrlError("MISSING_HOST", "URL 缺少主机名")

    is_ip = False
    try:
        ip = ipaddress.ip_address(host_candidate)
        is_ip = True
        if not is_public_ip(ip):
            raise UrlError("UNSAFE_HOST", "禁止访问本机、私有、链路本地或保留 IP 地址")
        ascii_host = ip.compressed
        display_host = ascii_host
        host_for_netloc = f"[{ascii_host}]" if ip.version == 6 else ascii_host
    except ValueError as exc:
        if isinstance(exc, UrlError):
            raise
        # 域名 / IDN
        normalized_display = unicodedata.normalize("NFC", host_candidate).lower()
        try:
            ascii_host = normalized_display.encode("idna").decode("ascii").lower()
        except UnicodeError as idna_exc:
            raise UrlError("INVALID_HOST", "主机名无法转换为 ASCII（IDN 不合法）") from idna_exc
        if not ascii_host or len(ascii_host) > 253:
            raise UrlError("INVALID_HOST", "主机名长度不合法")
        if ascii_host in BLOCKED_HOSTS or any(ascii_host.endswith(s) for s in BLOCKED_HOST_SUFFIXES):
            raise UrlError("UNSAFE_HOST", "禁止访问本机或内网主机名")
        if "." not in ascii_host:
            raise UrlError("UNSAFE_HOST", "禁止访问单段内网主机名")
        labels = ascii_host.split(".")
        if any(not LABEL_RE.match(label) for label in labels):
            raise UrlError("INVALID_HOST", "主机名包含非法字符")
        display_host = normalized_display if normalized_display.isascii() is False else ascii_host
        host_for_netloc = ascii_host

    resolved_port = port if port is not None else DEFAULT_PORTS[scheme]
    return ParsedUrl(
        raw_url=cleaned,
        scheme=scheme,
        host=ascii_host,
        display_host=display_host,
        host_for_netloc=host_for_netloc,
        registrable_domain=ascii_host if is_ip else registrable_domain(ascii_host),
        port=resolved_port,
        is_ip=is_ip,
        path=parts.path,
        query=parts.query,
    )


def _is_tracking_param(key: str) -> bool:
    lowered = key.lower()
    return lowered in TRACKING_PARAMS or any(lowered.startswith(p) for p in TRACKING_PREFIXES)


def normalize_url(raw_url: str) -> NormalizedUrl:
    """Normalize a candidate URL for deduplication; never returns unsafe URLs."""
    parsed = parse_safe_url(raw_url)
    path = parsed.path or "/"
    if len(path) > 1:
        path = path.rstrip("/") or "/"

    kept: list[tuple[str, str]] = []
    removed: list[str] = []
    for key, value in parse_qsl(parsed.query, keep_blank_values=True):
        if _is_tracking_param(key):
            removed.append(key)
        else:
            kept.append((key, value))
    kept.sort(key=lambda pair: (pair[0], pair[1]))
    query = urlencode(kept, doseq=False)

    explicit_port = None
    if parsed.port != DEFAULT_PORTS[parsed.scheme]:
        explicit_port = parsed.port
    netloc = parsed.host_for_netloc + (f":{explicit_port}" if explicit_port is not None else "")
    normalized = urlunsplit((parsed.scheme, netloc, path, query, ""))

    display_host = parsed.display_host if parsed.is_ip is False else parsed.host_for_netloc
    display_netloc = display_host + (f":{explicit_port}" if explicit_port is not None else "")
    display_url = urlunsplit((parsed.scheme, display_netloc, path, query, ""))

    return NormalizedUrl(
        raw_url=parsed.raw_url,
        normalized_url=normalized,
        display_url=display_url,
        scheme=parsed.scheme,
        host=parsed.host,
        display_host=parsed.display_host,
        registrable_domain=parsed.registrable_domain,
        port=parsed.port,
        path=path,
        query=query,
        removed_tracking_params=tuple(removed),
    )
