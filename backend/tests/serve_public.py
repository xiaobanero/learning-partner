"""Start the isolated public HTTPS server used by the phase 04 browser test.

The certificate and data directory are created under the system temp folder,
outside the repository, and are not reused by the local Playwright servers.
"""

import datetime
import ipaddress
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import uvicorn
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

PORT = "18734"
BASE = f"https://127.0.0.1:{PORT}"
PASSWORD = "e2e-admin-pass"


def certificate(folder: Path):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "127.0.0.1")])
    now = datetime.datetime.now(datetime.UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - datetime.timedelta(minutes=5))
        .not_valid_after(now + datetime.timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.IPAddress(ipaddress.IPv4Address("127.0.0.1"))]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    key_path = folder / "key.pem"
    cert_path = folder / "cert.pem"
    key_path.write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
    )
    cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    return key_path, cert_path


def main():
    data = tempfile.mkdtemp(prefix="study-buddy-public-e2e-")
    certs = Path(tempfile.mkdtemp(prefix="study-buddy-public-cert-"))
    key_path, cert_path = certificate(certs)
    env = os.environ.copy()
    env.update(
        APP_DATA_DIR=data,
        ACCESS_MODE="public",
        PUBLIC_BASE_URL=BASE,
        PYTHONIOENCODING="utf-8",
    )
    init = subprocess.run(
        [sys.executable, "-m", "app.cli", "init-admin"],
        input=PASSWORD + "\n",
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        check=False,
    )
    if init.returncode != 0:
        sys.stderr.write(init.stderr or "init-admin failed\n")
        raise SystemExit(init.returncode)
    os.environ.update(env)
    uvicorn.run(
        "app.main:create_app",
        factory=True,
        host="127.0.0.1",
        port=int(PORT),
        ssl_keyfile=str(key_path),
        ssl_certfile=str(cert_path),
        access_log=False,
    )


if __name__ == "__main__":
    main()
