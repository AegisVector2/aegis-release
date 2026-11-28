
import time
import hashlib

from models import Telemetry

from services.trust import (
    TrustService,
    file_sha256,
    verify_file_integrity,
    verify_manifest,
    sign_telemetry,
    verify_signature
)


# Cheie utilizata exclusiv pentru testare
CHEIE_TEST = b"demo-key"


# Construim un mesaj de telemetrie semnat
def create_telemetry(
    id_antena="T1",
    stare="damaged",
    timestamp=None,
    nonce="12345"
):

    if timestamp is None:
        timestamp = int(time.time())

    mesaj = Telemetry(
        tower_id=id_antena,
        status=stare,
        timestamp=timestamp,
        nonce=nonce,
        signature="placeholder"
    )

    mesaj.signature = sign_telemetry(mesaj, CHEIE_TEST)

    return mesaj


# Verificam calcularea amprentei SHA-256
def test_file_sha256(tmp_path):

    cale = tmp_path / "test.txt"
    continut = b"Aegis Vector"

    cale.write_bytes(continut)

    hash_asteptat = hashlib.sha256(continut).hexdigest()

    assert file_sha256(cale) == hash_asteptat


# Verificam detectarea modificarii unui fisier
def test_file_integrity(tmp_path):

    cale = tmp_path / "test.txt"
    cale.write_text("Aegis Vector")

    hash_initial = file_sha256(cale)

    assert verify_file_integrity(cale, hash_initial)

    cale.write_text("Modified data")

    assert not verify_file_integrity(cale, hash_initial)


# Verificam cazul unui fisier inexistent
def test_missing_file(tmp_path):

    cale = tmp_path / "missing.txt"

    assert not verify_file_integrity(cale, "0" * 64)


# Verificam manifestul fisierelor
def test_verify_manifest(tmp_path):

    cale = tmp_path / "test.txt"
    cale.write_bytes(b"Aegis Vector")

    manifest = tmp_path / "manifest.csv"

    manifest.write_text(
        "path,size_bytes,sha256\n"
        f"test.txt,{cale.stat().st_size},{file_sha256(cale)}\n"
    )

    rezultate = verify_manifest(manifest, tmp_path)

    assert len(rezultate) == 1
    assert rezultate[0]["verified"]

    cale.write_bytes(b"Modified data")

    rezultate = verify_manifest(manifest, tmp_path)

    assert not rezultate[0]["verified"]


# Verificam semnatura unui mesaj
def test_valid_signature():

    mesaj = create_telemetry()

    assert verify_signature(mesaj, CHEIE_TEST)


# Verificam detectarea unui mesaj modificat
def test_invalid_signature():

    mesaj = create_telemetry()

    mesaj.status = "operational"

    assert not verify_signature(mesaj, CHEIE_TEST)


# Verificam acceptarea unui mesaj autentic
def test_valid_telemetry():

    trust = TrustService({"T1": CHEIE_TEST})

    mesaj = create_telemetry()

    rezultat = trust.verify_telemetry(mesaj)

    assert rezultat["accepted"]
    assert rezultat["reason"] == "verified"


# Verificam respingerea unei antene necunoscute
def test_unknown_tower():

    trust = TrustService({"T1": CHEIE_TEST})

    mesaj = create_telemetry(id_antena="T999")

    rezultat = trust.verify_telemetry(mesaj)

    assert not rezultat["accepted"]
    assert rezultat["reason"] == "unknown_tower"


# Verificam respingerea mesajelor expirate
def test_expired_timestamp():

    trust = TrustService({"T1": CHEIE_TEST})

    mesaj = create_telemetry(
        timestamp=int(time.time()) - 600
    )

    rezultat = trust.verify_telemetry(mesaj)

    assert not rezultat["accepted"]
    assert rezultat["reason"] == "expired_timestamp"


# Verificam respingerea mesajelor din viitor
def test_future_timestamp():

    trust = TrustService({"T1": CHEIE_TEST})

    mesaj = create_telemetry(
        timestamp=int(time.time()) + 600
    )

    rezultat = trust.verify_telemetry(mesaj)

    assert not rezultat["accepted"]
    assert rezultat["reason"] == "future_timestamp"


# Verificam detectarea atacurilor replay
def test_replay_detection():

    trust = TrustService({"T1": CHEIE_TEST})

    mesaj = create_telemetry()

    assert trust.verify_telemetry(mesaj)["accepted"]

    rezultat = trust.verify_telemetry(mesaj)

    assert not rezultat["accepted"]
    assert rezultat["reason"] == "replay_detected"


# Verificam respingerea starilor mai vechi
def test_outdated_state():

    trust = TrustService({"T1": CHEIE_TEST})

    timp = int(time.time())

    mesaj1 = create_telemetry(
        timestamp=timp,
        nonce="1"
    )

    mesaj2 = create_telemetry(
        timestamp=timp - 60,
        nonce="2"
    )

    assert trust.verify_telemetry(mesaj1)["accepted"]

    rezultat = trust.verify_telemetry(mesaj2)

    assert not rezultat["accepted"]
    assert rezultat["reason"] == "outdated_state"


# Verificam pastrarea ultimei stari autentificate
def test_last_verified_state():

    trust = TrustService({"T1": CHEIE_TEST})

    mesaj = create_telemetry()

    assert trust.verify_telemetry(mesaj)["accepted"]

    mesaj.status = "operational"

    rezultat = trust.verify_telemetry(mesaj)

    assert not rezultat["accepted"]
    assert rezultat["reason"] == "invalid_signature"

    stare = trust.get_last_verified_state("T1")

    assert stare["status"] == "damaged"


# Verificam cazul in care nu exista o stare autentificata
def test_missing_verified_state():

    trust = TrustService({"T1": CHEIE_TEST})

    assert trust.get_last_verified_state("T1") is None
