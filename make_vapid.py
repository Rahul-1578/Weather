"""Run once:  python make_vapid.py   -> prints the two keys for Web Push (needs `pip install pywebpush`)."""
import base64

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

b64 = lambda raw: base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
key = ec.generate_private_key(ec.SECP256R1())
private = b64(key.private_numbers().private_value.to_bytes(32, "big"))
public = b64(key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint))
print("PowerShell:\n  $env:VAPID_PUBLIC_KEY=\"%s\"\n  $env:VAPID_PRIVATE_KEY=\"%s\"\n  $env:VAPID_SUBJECT=\"mailto:you@example.com\"" % (public, private))
print("\nLinux/Mac:\n  export VAPID_PUBLIC_KEY=%s\n  export VAPID_PRIVATE_KEY=%s\n  export VAPID_SUBJECT=mailto:you@example.com" % (public, private))
print("\nKeep the private key secret. Then start the app: python web_app.py")
