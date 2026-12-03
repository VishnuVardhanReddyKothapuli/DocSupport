import ipaddress
import socket
from urllib.parse import urlparse
from fastapi import HTTPException, status


def validate_external_url(url: str, label: str = "URL") -> str:
    """
    Validates that a user-supplied URL is a public http/https URL and does not
    resolve to loopback, private, link-local, or reserved IP ranges (SSRF guard).
    """
    cleaned = (url or "").strip()
    if not cleaned:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"{label} cannot be empty.",
        )
    if cleaned.startswith("-"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid {label}: cannot start with '-'.",
        )

    parsed = urlparse(cleaned)
    if parsed.scheme.lower() not in ("http", "https") or not parsed.hostname:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid {label}: only http:// and https:// URLs are allowed.",
        )

    hostname = parsed.hostname
    if hostname.lower() in ("localhost", "localhost.localdomain"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid {label}: local hostnames are not allowed.",
        )

    try:
        addr_infos = socket.getaddrinfo(hostname, parsed.port or (443 if parsed.scheme == "https" else 80))
    except socket.gaierror:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Could not resolve hostname for {label}: {hostname}",
        )

    for info in addr_infos:
        ip_str = info[4][0]
        try:
            ip_obj = ipaddress.ip_address(ip_str)
        except ValueError:
            continue
        if (
            ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
            or ip_obj.is_unspecified
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid {label}: private or internal network addresses are not allowed.",
            )

    return cleaned
