"""Optional "remember this bank's PDF password" (FR-IMP-03). Stored AES-GCM-encrypted with FINSIGHT_DOCUMENT_KEY
(64 hex chars, server-side only). Without the key the feature is off. These are statement PDF passwords, never
online-banking credentials (FR-IMP-19). The password is never logged and never sent to Claude."""

import os
import uuid

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy.orm import Session

from finsight.core.config import get_settings
from finsight.core.errors import Unprocessable
from finsight.imports.models import SavedPdfPassword


def _key() -> bytes | None:
    k = get_settings().document_key
    if not k:
        return None
    try:
        raw = bytes.fromhex(k)
    except ValueError:
        raw = b""
    if len(raw) != 32:
        raise Unprocessable("document_key_invalid", "FINSIGHT_DOCUMENT_KEY must be 64 hex characters.")
    return raw


def available() -> bool:
    return _key() is not None


def save(db: Session, institution_id: uuid.UUID, password: str) -> None:
    key = _key()
    if key is None:
        raise Unprocessable("password_store_off", "Saving PDF passwords is turned off on this server.")
    nonce = os.urandom(12)
    ct = nonce + AESGCM(key).encrypt(nonce, password.encode(), str(institution_id).encode())
    row = db.get(SavedPdfPassword, institution_id)
    if row:
        row.ciphertext = ct
    else:
        db.add(SavedPdfPassword(institution_id=institution_id, ciphertext=ct))
    db.flush()


def load(db: Session, institution_id: uuid.UUID) -> str | None:
    key = _key()
    row = db.get(SavedPdfPassword, institution_id)
    if key is None or row is None:
        return None
    nonce, ct = row.ciphertext[:12], row.ciphertext[12:]
    return AESGCM(key).decrypt(nonce, ct, str(institution_id).encode()).decode()


def forget(db: Session, institution_id: uuid.UUID) -> None:
    row = db.get(SavedPdfPassword, institution_id)
    if row:
        db.delete(row)
        db.flush()
