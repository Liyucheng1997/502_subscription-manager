"""Web Push（RFC 8291 / 8292），只依赖 cryptography。"""
import base64
import json
import os
import struct
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes, hmac, serialization
from cryptography.hazmat.primitives.asymmetric import ec, utils
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

ALLOWED = ('fcm.googleapis.com', 'web.push.apple.com', 'updates.push.services.mozilla.com', 'notify.windows.com')


def b64(raw):
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode()


def unb64(text):
    return base64.urlsafe_b64decode(text + '=' * (-len(text) % 4))


def point(key):
    return key.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def new_vapid():
    key = ec.generate_private_key(ec.SECP256R1())
    return {'private': b64(key.private_numbers().private_value.to_bytes(32, 'big')), 'public': b64(point(key))}


def allowed(endpoint):
    url = urlsplit(endpoint)
    return url.scheme == 'https' and url.port in (None, 443) and any(url.hostname == h or (url.hostname or '').endswith('.' + h) for h in ALLOWED)


def _mac(key, data):
    h = hmac.HMAC(key, hashes.SHA256())
    h.update(data)
    return h.finalize()


def encrypt(payload, p256dh, auth, local=None, salt=None):
    local = local or ec.generate_private_key(ec.SECP256R1())
    salt = salt or os.urandom(16)
    theirs, ours = unb64(p256dh), point(local)
    shared = local.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), theirs))
    ikm = _mac(_mac(unb64(auth), shared), b'WebPush: info\0' + theirs + ours + b'\x01')
    prk = _mac(salt, ikm)
    cek = _mac(prk, b'Content-Encoding: aes128gcm\0\x01')[:16]
    nonce = _mac(prk, b'Content-Encoding: nonce\0\x01')[:12]
    return salt + struct.pack('!IB', 4096, len(ours)) + ours + AESGCM(cek).encrypt(nonce, payload + b'\x02', None)


def vapid_header(endpoint, vapid, subject):
    url = urlsplit(endpoint)
    key = ec.derive_private_key(int.from_bytes(unb64(vapid['private']), 'big'), ec.SECP256R1())
    part = lambda x: b64(json.dumps(x, separators=(',', ':')).encode())
    unsigned = part({'typ': 'JWT', 'alg': 'ES256'}) + '.' + part({'aud': f'{url.scheme}://{url.netloc}', 'exp': int(time.time()) + 12 * 3600, 'sub': subject})
    r, s = utils.decode_dss_signature(key.sign(unsigned.encode(), ec.ECDSA(hashes.SHA256())))
    return f"vapid t={unsigned}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={vapid['public']}"


def send(subscription, message, vapid, subject):
    """成功 True；订阅已失效 None（应删除）；其他失败 False。"""
    body = encrypt(json.dumps(message, ensure_ascii=False).encode(), subscription['p256dh'], subscription['auth'])
    request = urllib.request.Request(subscription['endpoint'], data=body, method='POST', headers={
        'Content-Type': 'application/octet-stream', 'Content-Encoding': 'aes128gcm', 'TTL': '86400', 'Urgency': 'normal', 'Authorization': vapid_header(subscription['endpoint'], vapid, subject)})
    try:
        with urllib.request.urlopen(request, timeout=15):
            return True
    except urllib.error.HTTPError as exc:
        return None if exc.code in (404, 410) else False
    except OSError:
        return False
