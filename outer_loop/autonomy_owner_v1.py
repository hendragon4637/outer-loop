"""Owner-side trust tooling. Run on the OWNER's trusted machine, not by the Executor.

  python -m outer_loop.autonomy_owner_v1 keygen --out-dir ~/.outer-loop-owner
  python -m outer_loop.autonomy_owner_v1 sign --key owner.key --policy policy.json --out policy.signed.json
  python -m outer_loop.autonomy_owner_v1 verify --pubkey owner.pub --signed policy.signed.json

The device only ever needs owner.pub (OUTER_LOOP_AUTONOMY_OWNER_PUBKEY_FILE). The private key
never has to touch the AI device. Review the policy JSON before signing: the signature is the
owner's advance authorization of that exact project/criteria/paths/budget/expiry.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

from . import autonomy_policy_v1 as pol


def keygen(out_dir: Path) -> dict[str, str]:
    from cryptography.hazmat.primitives import serialization as ser
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    out_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    priv, pub = out_dir / "owner.key", out_dir / "owner.pub"
    if priv.exists() or pub.exists():
        raise FileExistsError("refusing to overwrite an existing owner key")
    key = Ed25519PrivateKey.generate()
    fd = os.open(priv, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption()))
    pem = key.public_key().public_bytes(ser.Encoding.PEM, ser.PublicFormat.SubjectPublicKeyInfo)
    pub.write_bytes(pem)
    return {"private_key": str(priv), "public_key": str(pub), "fingerprint_sha256": hashlib.sha256(pem).hexdigest()}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("keygen"); k.add_argument("--out-dir", type=Path, required=True)
    s = sub.add_parser("sign")
    s.add_argument("--key", type=Path, required=True); s.add_argument("--policy", type=Path, required=True)
    s.add_argument("--out", type=Path, required=True)
    f = sub.add_parser("fingerprint"); f.add_argument("--pubkey", type=Path, required=True)
    v = sub.add_parser("verify")
    v.add_argument("--pubkey", type=Path, required=True); v.add_argument("--signed", type=Path, required=True)
    a = ap.parse_args(argv)
    if a.cmd == "keygen":
        print(json.dumps(keygen(a.out_dir), indent=2)); return 0
    if a.cmd == "sign":
        policy = json.loads(a.policy.read_text())
        pol.validate_shape(policy)
        a.out.write_text(json.dumps(pol.sign(policy, a.key.read_bytes()), indent=2, sort_keys=True))
        print(f"signed {policy.get('policy_id')} -> {a.out}"); return 0
    if a.cmd == "fingerprint":
        print(hashlib.sha256(a.pubkey.read_bytes()).hexdigest()); return 0
    os.environ["OUTER_LOOP_AUTONOMY_OWNER_PUBKEY_FILE"] = str(a.pubkey)
    try:
        policy = pol.load_verified(json.loads(a.signed.read_text()))
    except pol.PolicyDenied as exc:
        print("INVALID:", exc, file=sys.stderr); return 2
    print("VALID", policy["policy_id"], policy["tier"], "expires", policy["expires_at"], "owner_key_sha256", hashlib.sha256(a.pubkey.read_bytes()).hexdigest()); return 0


if __name__ == "__main__":
    raise SystemExit(main())
