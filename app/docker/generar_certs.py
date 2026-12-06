"""
GesZoo · genera (solo si no existen o están por caducar) una CA privada y los
certificados TLS internos: PostgreSQL, Redis, Daphne y el Caddy propio de la app.
Se ejecuta en el servicio "certs" con la propia imagen de la aplicación: no necesita Internet.

  /ca      -> ca.key + ca.crt                      (solo este contenedor)
  /db      -> db.crt, db.key, ca.crt               -> postgres
  /redis   -> redis.crt, redis.key, ca.crt         -> redis (rediss://)
  /front   -> front.crt, front.key, ca.crt         -> Caddy de la app (geszoo-front)
  /public  -> ca.crt, web.crt, web.key             -> django (CA para BD/Redis;
                                                      web.* para Daphne TLS)
El certificado PÚBLICO de geszoo.polsatecles.com lo obtiene y renueva el edge (Caddy).
"""
import datetime as dt
import ipaddress
import os
import pwd
import shutil
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

DOMAIN = os.environ.get("DOMAIN", "localhost")
DIAS = int(os.environ.get("CERT_DAYS", "825"))
CA, DB, REDIS, FRONT, PUBLIC = (Path(p) for p in ("/ca", "/db", "/redis", "/front", "/public"))


def nombre(cn):
    return x509.Name([
        x509.NameAttribute(NameOID.COUNTRY_NAME, "ES"),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "GesZoo"),
        x509.NameAttribute(NameOID.COMMON_NAME, cn),
    ])


def guardar_clave(clave, ruta):
    ruta.write_bytes(clave.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.TraditionalOpenSSL, serialization.NoEncryption()))
    ruta.chmod(0o600)


def guardar_cert(cert, ruta):
    ruta.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    ruta.chmod(0o644)


def cargar_o_crear_ca():
    clave_p, cert_p = CA / "ca.key", CA / "ca.crt"
    if clave_p.exists() and cert_p.exists():
        return (serialization.load_pem_private_key(clave_p.read_bytes(), None),
                x509.load_pem_x509_certificate(cert_p.read_bytes()))
    print("[certs] Generando CA privada")
    clave = rsa.generate_private_key(public_exponent=65537, key_size=4096)
    ahora = dt.datetime.now(dt.timezone.utc)
    cert = (x509.CertificateBuilder()
            .subject_name(nombre("GesZoo CA interna")).issuer_name(nombre("GesZoo CA interna"))
            .public_key(clave.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(ahora - dt.timedelta(minutes=5)).not_valid_after(ahora + dt.timedelta(days=3650))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True,
                                         content_commitment=False, key_encipherment=False, data_encipherment=False,
                                         key_agreement=False, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(clave.public_key()), critical=False)
            .sign(clave, hashes.SHA256()))
    guardar_clave(clave, clave_p)
    guardar_cert(cert, cert_p)
    return clave, cert


def nombres_alternativos(nombres):
    """DNS o IP según corresponda (los navegadores exigen IP en el SAN si se accede por IP)."""
    san, vistos = [], set()
    for n in list(nombres) + ["127.0.0.1"]:
        if not n or n in vistos:
            continue
        vistos.add(n)
        try:
            san.append(x509.IPAddress(ipaddress.ip_address(n)))
        except ValueError:
            san.append(x509.DNSName(n))
    return san


def cubre(crt, nombres):
    """True si el certificado existente incluye todos los nombres/IP, está firmado por la
    CA actual y le quedan al menos 30 días (si no, se regenera: el servicio 'certs' corre
    en cada despliegue, así que los certificados internos se renuevan solos)."""
    try:
        cert = x509.load_pem_x509_certificate(crt.read_bytes())
        if cert.issuer != ca_cert.subject:
            return False
        if cert.not_valid_after_utc - dt.datetime.now(dt.timezone.utc) < dt.timedelta(days=30):
            return False
        actuales = {str(v.value) for v in cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value}
    except Exception:
        return False
    pedidos = {str(v.value) for v in nombres_alternativos(nombres)}
    return pedidos <= actuales


def firmar(directorio, nombre_fich, cn, dns):
    crt, key = directorio / f"{nombre_fich}.crt", directorio / f"{nombre_fich}.key"
    if crt.exists() and key.exists():
        if cubre(crt, dns):
            print(f"[certs] {nombre_fich}.crt ya existe y es válido para {', '.join(n for n in dns if n)}, se conserva")
            return
        print(f"[certs] {nombre_fich}.crt no incluye todos los nombres/IP pedidos: se regenera")
    print(f"[certs] Generando certificado {nombre_fich} ({', '.join(dns)})")
    clave = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ahora = dt.datetime.now(dt.timezone.utc)
    san = nombres_alternativos(dns)
    cert = (x509.CertificateBuilder()
            .subject_name(nombre(cn)).issuer_name(ca_cert.subject)
            .public_key(clave.public_key()).serial_number(x509.random_serial_number())
            .not_valid_before(ahora - dt.timedelta(minutes=5)).not_valid_after(ahora + dt.timedelta(days=DIAS))
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.SubjectAlternativeName(san), critical=False)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.KeyUsage(digital_signature=True, key_encipherment=True, key_cert_sign=False,
                                         crl_sign=False, content_commitment=False, data_encipherment=False,
                                         key_agreement=False, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_clave.public_key()), critical=False)
            .sign(ca_clave, hashes.SHA256()))
    guardar_clave(clave, key)
    guardar_cert(cert, crt)


def permitir_lectura(ruta, usuario):
    """Cede la clave privada al usuario que la consumirá (Daphne corre como 'app',
    no como root). Si el usuario no existe en esta imagen, se deja 0640 como mejor
    esfuerzo. La clave sigue viviendo solo en un volumen interno montado en ese
    servicio."""
    try:
        info = pwd.getpwnam(usuario)
        os.chown(ruta, info.pw_uid, info.pw_gid)
        ruta.chmod(0o600)
    except (KeyError, PermissionError, OSError):
        ruta.chmod(0o640)


if __name__ == "__main__":
    for d in (CA, DB, REDIS, FRONT, PUBLIC):
        d.mkdir(parents=True, exist_ok=True)
    ca_clave, ca_cert = cargar_o_crear_ca()
    firmar(DB, "db", "db", ["db", "localhost", "geszoo-db"])
    firmar(REDIS, "redis", "redis", ["redis", "redis-seguridad", "localhost"])
    # Daphne (Caddy de la app -> web por TLS). La clave se cede a 'app' (Daphne no es root).
    firmar(PUBLIC, "web", "web", ["web", "localhost"])
    permitir_lectura(PUBLIC / "web.key", "app")
    # Caddy de la app: dominio público + nombres con los que lo encuentra el edge en la
    # red 'proxy' (reverse_proxy https://geszoo-front:8443, SNI geszoo-front).
    extra = [h.strip() for h in os.environ.get("CERT_EXTRA_NAMES", "").split(",")]
    firmar(FRONT, "front", DOMAIN, [DOMAIN, "localhost", "front", "geszoo-front"] + extra)
    # La imagen de Caddy corre como root y lee la clave 0600 sin más.
    for d in (DB, REDIS, FRONT, PUBLIC):
        shutil.copyfile(CA / "ca.crt", d / "ca.crt")
        (d / "ca.crt").chmod(0o644)
    print("[certs] OK")
