#!/usr/bin/env python3
"""One-time Tesla Fleet API setup for www.marcshaw.co.

    python scripts/tesla_setup.py keygen     # write private/tesla-private-key.pem and private/tesla-token-key.txt
    python scripts/tesla_setup.py register   # register the partner domain (after the public key is live)
    python scripts/tesla_setup.py check      # confirm Tesla sees the same public key

`keygen` refuses to overwrite existing files, and it never prints secrets. Copy
the file contents into Vercel as Sensitive Production env vars
(TESLA_PRIVATE_KEY, TESLA_TOKEN_KEY). `register` and `check` read
TESLA_CLIENT_ID / TESLA_CLIENT_SECRET from the environment or .env.local.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / 'private'
KEY_FILE = PRIVATE / 'tesla-private-key.pem'
TOKEN_KEY_FILE = PRIVATE / 'tesla-token-key.txt'
TOKEN_URL = 'https://fleet-auth.prd.vn.cloud.tesla.com/oauth2/v3/token'


def _env():
    load_dotenv(ROOT / '.env', interpolate=False)
    load_dotenv(ROOT / '.env.local', interpolate=False, override=True)
    fleet = (os.getenv('TESLA_FLEET_BASE_URL') or 'https://fleet-api.prd.na.vn.cloud.tesla.com').rstrip('/')
    domain = os.getenv('TESLA_PARTNER_DOMAIN') or 'www.marcshaw.co'
    return fleet, domain


def keygen() -> None:
    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    PRIVATE.mkdir(exist_ok=True)
    for path in (KEY_FILE, TOKEN_KEY_FILE):
        if path.exists():
            raise SystemExit(f'{path} already exists; refusing to overwrite.')
    key = ec.generate_private_key(ec.SECP256R1())
    KEY_FILE.write_bytes(key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                           serialization.NoEncryption()))
    TOKEN_KEY_FILE.write_text(Fernet.generate_key().decode('ascii') + '\n')
    os.chmod(KEY_FILE, 0o600)
    os.chmod(TOKEN_KEY_FILE, 0o600)
    print(f'Wrote {KEY_FILE.relative_to(ROOT)} and {TOKEN_KEY_FILE.relative_to(ROOT)} (gitignored).')
    print('Add them to Vercel (Production only, Sensitive), for example:')
    print('  vercel env add TESLA_PRIVATE_KEY production --sensitive --project mlsii-website < private/tesla-private-key.pem')
    print('  vercel env add TESLA_TOKEN_KEY production --sensitive --project mlsii-website < private/tesla-token-key.txt')


def _partner_token(fleet: str) -> str:
    client_id, secret = os.getenv('TESLA_CLIENT_ID'), os.getenv('TESLA_CLIENT_SECRET')
    if not client_id or not secret:
        raise SystemExit('TESLA_CLIENT_ID and TESLA_CLIENT_SECRET are required.')
    resp = requests.post(TOKEN_URL, data={
        'grant_type': 'client_credentials', 'client_id': client_id, 'client_secret': secret,
        'scope': 'openid vehicle_device_data vehicle_cmds vehicle_charging_cmds', 'audience': fleet,
    }, timeout=20)
    resp.raise_for_status()
    return resp.json()['access_token']


def register() -> None:
    fleet, domain = _env()
    live = requests.get(f'https://{domain}/.well-known/appspecific/com.tesla.3p.public-key.pem', timeout=20)
    if live.status_code != 200 or 'BEGIN PUBLIC KEY' not in live.text:
        raise SystemExit(f'Public key is not live at https://{domain} yet (HTTP {live.status_code}). Deploy first.')
    resp = requests.post(f'{fleet}/api/1/partner_accounts', json={'domain': domain}, timeout=20,
                         headers={'Authorization': f'Bearer {_partner_token(fleet)}'})
    print('register status:', resp.status_code)
    print(resp.text[:600])
    resp.raise_for_status()
    print(f'\nRegistered {domain}. Next: open https://tesla.com/_ak/{domain} on your phone to pair the virtual key.')


def check() -> None:
    fleet, domain = _env()
    resp = requests.get(f'{fleet}/api/1/partner_accounts/public_key', params={'domain': domain}, timeout=20,
                        headers={'Authorization': f'Bearer {_partner_token(fleet)}'})
    print('status:', resp.status_code)
    registered = ((resp.json() or {}).get('response') or {}).get('public_key', '') if resp.ok else ''
    live = requests.get(f'https://{domain}/.well-known/appspecific/com.tesla.3p.public-key.pem', timeout=20).text
    if registered and live:
        from cryptography.hazmat.primitives import serialization
        point = serialization.load_pem_public_key(live.encode()).public_bytes(
            serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint).hex()
        print('match' if point.lower() == registered.lower() else 'MISMATCH: re-run register')
    else:
        print(resp.text[:600])


if __name__ == '__main__':
    commands = {'keygen': keygen, 'register': register, 'check': check}
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        raise SystemExit(__doc__)
    commands[sys.argv[1]]()
