"""Redline for Word: citation spellcheck as you type.

    redline word              install the add-in for this user, then serve it (leave it running while you write)
    redline word --remove     take the add-in and its certificate off this machine

Word only loads add-ins over HTTPS, so this makes a certificate for https://localhost. The authority that
signs it exists for that one signature: its private key is never written down, so trusting it lets nobody,
Redline included, vouch for any other site.
"""
import datetime
import hashlib
import os
import subprocess
import sys
from pathlib import Path
from xml.sax.saxutils import escape

ADDIN_ID = "6f0f7c0e-6c1b-4a57-9a53-2d0f6b1f2c11"
PORT = 8765
DAYS = 800  # Apple refuses TLS certificates valid for longer than 825 days
MAC_WEF = Path("Library/Containers/com.microsoft.Word/Data/Documents/wef")
CA_NAME = "Redline for Word (this computer only)"

# Word's popup takes its words from these, by id. It cannot show the evidence for one citation; the pane does.
STRINGS = {
    "Redline.Group": "Redline",
    "Redline.Button": "Check citations",
    "Redline.Brand": "Redline",
    "Redline.fake.Title": "This citation cannot be right",
    "Redline.fake.Sub": "Click the underlined text to see what is on that page",
    "Redline.overruled.Title": "This case was overruled",
    "Redline.overruled.Sub": "Click the underlined text to see what overruled it",
    "Redline.detail.Title": "The case exists, but a detail is off",
    "Redline.detail.Sub": "Click the underlined text to see which one",
}


def home():
    return Path(os.getenv("REDLINE_WORD_HOME") or Path.home() / ".redline" / "word")


def manifest(port=PORT):
    base = f"https://localhost:{port}"
    images = "".join(f'<bt:Image id="Icon.{n}" DefaultValue="{base}/static/img/word-{n}.png"/>' for n in (16, 32, 80))
    icon = "".join(f'<bt:Image size="{n}" resid="Icon.{n}"/>' for n in (16, 32, 80))
    strings = "\n        ".join(f'<bt:String id="{k}" DefaultValue="{escape(v)}"/>' for k, v in STRINGS.items())
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<OfficeApp xmlns="http://schemas.microsoft.com/office/appforoffice/1.1"
  xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
  xmlns:bt="http://schemas.microsoft.com/office/officeappbasictypes/1.0" xsi:type="TaskPaneApp">
  <Id>{ADDIN_ID}</Id>
  <Version>1.0.0.0</Version>
  <ProviderName>Redline</ProviderName>
  <DefaultLocale>en-US</DefaultLocale>
  <DisplayName DefaultValue="Redline"/>
  <Description DefaultValue="Underlines wrong and overruled case citations as you type, checked on this computer."/>
  <IconUrl DefaultValue="{base}/static/img/word-32.png"/>
  <HighResolutionIconUrl DefaultValue="{base}/static/img/word-64.png"/>
  <SupportUrl DefaultValue="https://github.com/PrinceJha-Qua/Redline"/>
  <Hosts>
    <Host Name="Document"/>
  </Hosts>
  <Requirements>
    <Sets DefaultMinVersion="1.1">
      <Set Name="SharedRuntime" MinVersion="1.1"/>
    </Sets>
  </Requirements>
  <DefaultSettings>
    <SourceLocation DefaultValue="{base}/word"/>
  </DefaultSettings>
  <Permissions>ReadWriteDocument</Permissions>
  <VersionOverrides xmlns="http://schemas.microsoft.com/office/taskpaneappversionoverrides" xsi:type="VersionOverridesV1_0">
    <Hosts>
      <Host xsi:type="Document">
        <Runtimes>
          <Runtime resid="Taskpane.Url" lifetime="long"/>
        </Runtimes>
        <DesktopFormFactor>
          <ExtensionPoint xsi:type="PrimaryCommandSurface">
            <OfficeTab id="TabHome">
              <Group id="Redline.HomeGroup">
                <Label resid="Redline.Group"/>
                <Icon>{icon}</Icon>
                <Control xsi:type="Button" id="Redline.Open">
                  <Label resid="Redline.Button"/>
                  <Supertip>
                    <Title resid="Redline.Button"/>
                    <Description resid="Redline.Tip"/>
                  </Supertip>
                  <Icon>{icon}</Icon>
                  <Action xsi:type="ShowTaskpane">
                    <TaskpaneId>Redline.Pane</TaskpaneId>
                    <SourceLocation resid="Taskpane.Url"/>
                  </Action>
                </Control>
              </Group>
            </OfficeTab>
          </ExtensionPoint>
        </DesktopFormFactor>
      </Host>
    </Hosts>
    <Resources>
      <bt:Images>{images}</bt:Images>
      <bt:Urls><bt:Url id="Taskpane.Url" DefaultValue="{base}/word"/></bt:Urls>
      <bt:ShortStrings>
        {strings}
      </bt:ShortStrings>
      <bt:LongStrings>
        <bt:String id="Redline.Tip" DefaultValue="Underline wrong and overruled case citations as you type. Redline checks them on this computer."/>
      </bt:LongStrings>
    </Resources>
  </VersionOverrides>
</OfficeApp>
"""


def make_certificate(folder):
    """Write ca.pem, cert.pem and key.pem to `folder`. The authority's own key is dropped, never saved."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    start = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1)

    def build(name, issuer, key):
        return (x509.CertificateBuilder().subject_name(name).issuer_name(issuer).public_key(key.public_key())
                .serial_number(x509.random_serial_number()).not_valid_before(start)
                .not_valid_after(start + datetime.timedelta(days=DAYS)))

    ca_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, CA_NAME)])
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "localhost")])
    ca_id = x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key())

    def usage(**on):
        every = dict.fromkeys(("digital_signature", "content_commitment", "key_encipherment", "data_encipherment",
                               "key_agreement", "key_cert_sign", "crl_sign", "encipher_only", "decipher_only"), False)
        return x509.KeyUsage(**{**every, **on})

    ca = (build(ca_name, ca_name, ca_key)
          .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
          .add_extension(usage(key_cert_sign=True, crl_sign=True), critical=True)
          .add_extension(ca_id, critical=False).sign(ca_key, hashes.SHA256()))
    cert = (build(name, ca_name, key)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
            .add_extension(usage(digital_signature=True, key_encipherment=True), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_subject_key_identifier(ca_id), critical=False)
            .sign(ca_key, hashes.SHA256()))

    folder.mkdir(parents=True, exist_ok=True)
    pem = serialization.Encoding.PEM
    (folder / "ca.pem").write_bytes(ca.public_bytes(pem))
    (folder / "cert.pem").write_bytes(cert.public_bytes(pem))
    secret = folder / "key.pem"
    secret.unlink(missing_ok=True)
    with os.fdopen(os.open(secret, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
        f.write(key.private_bytes(pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))


def certificate_ok(folder):
    """All three files are there and the certificate has at least 30 days left."""
    from cryptography import x509
    if not all((folder / n).exists() for n in ("ca.pem", "cert.pem", "key.pem")):
        return False
    cert = x509.load_pem_x509_certificate((folder / "cert.pem").read_bytes())
    return cert.not_valid_after_utc > datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=30)


def _security(*args):
    return subprocess.run(["/usr/bin/security", *map(str, args)], capture_output=True, text=True)


def _keychain():
    return Path.home() / "Library/Keychains/login.keychain-db"


def _trusted(folder):
    return _security("verify-cert", "-c", folder / "cert.pem", "-c", folder / "ca.pem", "-p", "ssl").returncode == 0


def _untrust(folder):
    ca = folder / "ca.pem"
    if not ca.exists():
        return
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization
    der = x509.load_pem_x509_certificate(ca.read_bytes()).public_bytes(serialization.Encoding.DER)
    _security("remove-trusted-cert", ca)
    _security("delete-certificate", "-Z", hashlib.sha1(der).hexdigest().upper(), _keychain())


def install(port=PORT, mac=None):
    """Make what Word needs. Returns the lines to show the person."""
    mac = sys.platform == "darwin" if mac is None else mac
    folder = home()
    if not certificate_ok(folder):
        if mac:
            _untrust(folder)
        make_certificate(folder)
    if mac and not _trusted(folder):
        print("macOS will ask for your password, so that Word accepts Redline's certificate for https://localhost.")
        r = _security("add-trusted-cert", "-r", "trustRoot", "-p", "ssl", "-k", _keychain(), folder / "ca.pem")
        if r.returncode:
            raise ValueError("macOS did not trust the certificate, so Word would refuse to load Redline. Run "
                             "`redline word` again and enter your password. " + r.stderr.strip())
    if not mac:
        path = folder / "manifest.xml"
        path.write_text(manifest(port), encoding="utf-8")
        return ["Automatic setup is for Word on a Mac. Here, do these two steps once (docs/WORD.md):",
                f"  1. Trust this certificate for your user: {folder / 'ca.pem'}",
                f"  2. Add this add-in to Word: {path}"]
    wef = Path.home() / MAC_WEF
    if not (Path.home() / "Library/Containers/com.microsoft.Word").exists():
        raise ValueError("Word for Mac was not found for this user. Open Word once, then run `redline word` again.")
    wef.mkdir(parents=True, exist_ok=True)
    path = wef / f"{ADDIN_ID}.manifest.xml"
    new = not path.exists() or path.read_text(encoding="utf-8") != manifest(port)
    if new:
        path.write_text(manifest(port), encoding="utf-8")
    return [("Quit Word and open it again. Then in" if new else "In") + " your document choose Home > Add-ins > Redline."]


def remove(mac=None):
    mac = sys.platform == "darwin" if mac is None else mac
    folder = home()
    if mac:
        _untrust(folder)
        (Path.home() / MAC_WEF / f"{ADDIN_ID}.manifest.xml").unlink(missing_ok=True)
    for n in ("ca.pem", "cert.pem", "key.pem", "manifest.xml"):
        (folder / n).unlink(missing_ok=True)
    return ["Redline is off this computer's Word. Quit and reopen Word to finish."]


def serve(port=PORT):
    import uvicorn
    folder = home()
    # No access log: nothing about a draft, not even when it was checked, is written anywhere.
    uvicorn.run("redline.api:app", host="127.0.0.1", port=port, log_level="warning", access_log=False,
                ssl_certfile=str(folder / "cert.pem"), ssl_keyfile=str(folder / "key.pem"))
