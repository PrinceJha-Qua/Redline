"""An independent date for a certificate: an RFC 3161 timestamp.

A timestamp authority signs a SHA-256 hash together with the time it received it. The signature shows that
whatever has that hash existed by then, without trusting the clock of the computer that made it.

`request` is the only function in Redline that connects to another computer. It runs only when a person asks
for a timestamp, and it sends only the hash. `verify` works offline.

    REDLINE_TSA_URL     the authority to ask (default: DigiCert's public server)
    REDLINE_TSA_ROOTS   a PEM file of root certificates to trust as well as Redline's own
"""
import base64
import binascii
import hmac
import os
import urllib.request
from pathlib import Path

from cryptography import x509
from rfc3161_client import HashAlgorithm, TimestampRequestBuilder, VerificationError, VerifierBuilder, decode_timestamp_response

DEFAULT_URL = "http://timestamp.digicert.com"  # plain HTTP by design: the answer is signed, and checked below
ROOTS = Path(__file__).parent / "tsa-roots.pem"
TIMEOUT = 15
MAX_ANSWER = 64 * 1024


class StampError(ValueError):
    """No timestamp could be had, or the one given is not valid."""


def url():
    return os.getenv("REDLINE_TSA_URL") or DEFAULT_URL


def _roots():
    extra = os.getenv("REDLINE_TSA_ROOTS")
    return [c for f in (ROOTS, *([extra] if extra else [])) for c in x509.load_pem_x509_certificates(Path(f).read_bytes())]


def _send(address, body):
    if not address.startswith(("http://", "https://")):
        raise StampError("REDLINE_TSA_URL must start with http:// or https://.")
    ask = urllib.request.Request(address, data=body, headers={"Content-Type": "application/timestamp-query",
                                                             "User-Agent": "timestamp-client"})
    with urllib.request.urlopen(ask, timeout=TIMEOUT) as answer:
        return answer.read(MAX_ANSWER + 1)


def request(content):
    """A timestamp over the SHA-256 of `content`. Only that hash and a random number are sent."""
    ask = TimestampRequestBuilder().data(content).hash_algorithm(HashAlgorithm.SHA256).build()
    try:
        answer = _send(url(), ask.as_bytes())
    except OSError as e:
        raise StampError(f"The timestamp service at {url()} could not be reached ({getattr(e, 'reason', None) or e}). "
                         "Try again, or make the certificate without a timestamp.") from None
    stamp = {"response": base64.b64encode(answer).decode()}
    verify(stamp, ask.message_imprint.message, nonce=ask.nonce)
    return stamp


def verify(stamp, digest, nonce=None):
    """{"time", "authority"} when `stamp` is a valid timestamp of `digest` (32 bytes); StampError when not."""
    try:
        raw = base64.b64decode(stamp["response"], validate=True)
        if len(raw) > MAX_ANSWER:
            raise ValueError
        answer = decode_timestamp_response(raw)
        info = answer.tst_info
        imprint = info.message_imprint.message
    except (KeyError, TypeError, ValueError, binascii.Error):
        raise StampError("The timestamp could not be read.") from None
    if not hmac.compare_digest(imprint, digest):
        raise StampError("The timestamp belongs to something else: it was not made for these contents.")
    try:
        VerifierBuilder(roots=_roots(), nonce=nonce).build().verify(answer, digest)
    except VerificationError as e:
        raise StampError(f"The timestamp's signature could not be verified against an authority Redline trusts ({e}).") from None
    return {"time": info.gen_time.strftime("%Y-%m-%dT%H:%M:%SZ"), "authority": _authority(answer)}


def _authority(answer):
    """The name on the certificate that signed, as the authority's own issuer vouches for it."""
    signer = next(iter(answer.signed_data.signer_infos))
    for der in answer.signed_data.certificates:
        c = x509.load_der_x509_certificate(der)
        if (c.issuer, c.serial_number) == (signer.issuer, signer.serial_number):
            names = [c.subject.get_attributes_for_oid(o) for o in (x509.NameOID.ORGANIZATION_NAME, x509.NameOID.COMMON_NAME)]
            return ", ".join(dict.fromkeys(str(n[0].value)[:120] for n in names if n)) or "unnamed"
    return "unnamed"
