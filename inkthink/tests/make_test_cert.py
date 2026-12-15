"""浏览器测试用：在给的文件夹里现生成一张自签证书 cert.pem 和私钥 cert.key（名字 localhost、127.0.0.1，两天有效），
打印 {"spki": 公钥 SPKI 的 sha256 base64}，给浏览器的 --ignore-certificate-errors-spki-list（2026-12-13 第四步第一批阶段 2a）。
没装 cryptography 时以 3 退出（tests/browser_lib.mjs 据此跳过这个测试）。不往仓库里写任何东西。

    python tests/make_test_cert.py <文件夹>
"""
import base64
import datetime
import hashlib
import ipaddress
import json
import sys
from pathlib import Path

try:
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
except ImportError:
    sys.exit(3)


def main(folder):
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "thinkpaper-test")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(minutes=5)).not_valid_after(now + datetime.timedelta(days=2))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost"),
                                                        x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]), False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), False)
            .sign(key, hashes.SHA256()))
    (folder / "cert.pem").write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    (folder / "cert.key").write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                        serialization.NoEncryption()))
    der = key.public_key().public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    print(json.dumps({"spki": base64.b64encode(hashlib.sha256(der).digest()).decode()}))


if __name__ == "__main__":
    main(sys.argv[1])
