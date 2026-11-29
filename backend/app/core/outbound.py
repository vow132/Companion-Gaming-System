"""Resolve an outbound hostname once and reject non-public destinations."""

import ipaddress
import socket


def public_addresses(host: str, port: int):
    if not host or not host.isprintable() or "%" in host:
        raise ValueError("目标主机地址无效")
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    for *_, sockaddr in addresses:
        ip = ipaddress.ip_address(sockaddr[0])
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if (
            not ip.is_global
            or ip.is_multicast
            or ip.is_reserved
            or getattr(ip, "sixtofour", None)
            or getattr(ip, "teredo", None)
        ):
            raise ValueError("目标主机必须解析为公网单播地址")
    if not addresses:
        raise ValueError("目标主机没有可用地址")
    return addresses
