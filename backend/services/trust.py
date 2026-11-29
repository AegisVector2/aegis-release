import hashlib
import hmac
import json
import time
import csv

from collections import deque
from pathlib import Path
from threading import Lock
from models import Telemetry


# Calculam amprenta SHA-256 a unui fisier
def file_sha256(cale):

    algoritm = hashlib.sha256()

    with open(cale, "rb") as fisier:
        while True:
            bloc = fisier.read(65536)

            if not bloc:
                break

            algoritm.update(bloc)

    return algoritm.hexdigest()


# Verificam integritatea unui fisier
def verify_file_integrity(cale, hash_asteptat):

    cale = Path(cale)

    if not cale.is_file():
        return False

    hash_calculat = file_sha256(cale)

    return hmac.compare_digest(
        hash_calculat,
        hash_asteptat.lower()
    )


# Verificam fisierele din manifestul Research
def verify_manifest(cale_manifest, director_radacina):

    rezultate = []
    director_radacina = Path(director_radacina).resolve()

    with open(cale_manifest, "r", encoding="utf-8") as fisier:

        cititor = csv.DictReader(fisier)

        for rand in cititor:

            cale = (director_radacina / rand["path"]).resolve()

            if not cale.is_relative_to(director_radacina):
                raise ValueError("Invalid manifest path")

            exista = cale.is_file()
            dimensiune_corecta = False
            hash_corect = False

            if exista:

                dimensiune_corecta = (
                    cale.stat().st_size == int(rand["size_bytes"])
                )

                hash_corect = verify_file_integrity(
                    cale,
                    rand["sha256"]
                )

            rezultate.append({
                "path": rand["path"],
                "exists": exista,
                "size_valid": dimensiune_corecta,
                "hash_valid": hash_corect,
                "verified": (
                    exista and dimensiune_corecta and hash_corect
                )
            })

    return rezultate


# Construim mesajul care trebuie autentificat
def telemetry_payload(telemetrie: Telemetry):

    date = {
        "tower_id": telemetrie.tower_id,
        "status": telemetrie.status,
        "timestamp": telemetrie.timestamp,
        "nonce": telemetrie.nonce
    }

    mesaj = json.dumps(
        date,
        sort_keys=True,
        separators=(",", ":")
    )

    return mesaj.encode("utf-8")


# Generam semnatura HMAC-SHA256
def sign_telemetry(telemetrie: Telemetry, cheie: bytes):

    mesaj = telemetry_payload(telemetrie)

    return hmac.new(
        cheie,
        mesaj,
        hashlib.sha256
    ).hexdigest()


# Verificam semnatura mesajului
def verify_signature(telemetrie: Telemetry, cheie: bytes):

    semnatura_asteptata = sign_telemetry(
        telemetrie,
        cheie
    )

    return hmac.compare_digest(
        semnatura_asteptata.encode("utf-8"),
        telemetrie.signature.encode("utf-8")
    )


class TrustService:

    def __init__(
        self,
        chei,
        durata_maxima=300,
        toleranta_viitor=30
    ):

        self.keys = dict(chei)
        self.max_age = durata_maxima
        self.future_tolerance = toleranta_viitor

        self.used_nonces = {}
        self.last_verified_states = {}

        self._events = deque(maxlen=1000)
        self.lock = Lock()


    # Verificam autenticitatea si validitatea telemetriei
    def verify_telemetry(self, telemetrie: Telemetry):

        with self.lock:

            timp_curent = int(time.time())

            rezultat = self._verify_telemetry(telemetrie, timp_curent)

            self._events.append({
                "tower_id": telemetrie.tower_id,
                "timestamp": timp_curent,
                "accepted": rezultat["accepted"],
                "reason": rezultat["reason"]
            })

            return rezultat


    # Validam telemetria cu lock-ul deja preluat
    def _verify_telemetry(self, telemetrie: Telemetry, timp_curent):

        id_antena = telemetrie.tower_id

        # Verificam daca antena este cunoscuta
        if id_antena not in self.keys:

            return {
                "accepted": False,
                "reason": "unknown_tower"
            }

        cheie = self.keys[id_antena]

        # Verificam semnatura
        if not verify_signature(telemetrie, cheie):

            return {
                "accepted": False,
                "reason": "invalid_signature"
            }

        # Verificam vechimea mesajului
        if timp_curent - telemetrie.timestamp > self.max_age:

            return {
                "accepted": False,
                "reason": "expired_timestamp"
            }

        # Verificam daca mesajul vine din viitor
        if telemetrie.timestamp - timp_curent > self.future_tolerance:

            return {
                "accepted": False,
                "reason": "future_timestamp"
            }

        # Eliminam nonce-urile care nu mai pot fi utilizate
        for identificator, expirare in list(self.used_nonces.items()):

            if expirare < timp_curent:
                del self.used_nonces[identificator]

        identificator = (
            id_antena,
            telemetrie.nonce
        )

        # Detectam atacurile replay
        if identificator in self.used_nonces:

            return {
                "accepted": False,
                "reason": "replay_detected"
            }

        # Nu acceptam stari mai vechi decat ultima stare
        if id_antena in self.last_verified_states:

            ultima_stare = self.last_verified_states[id_antena]

            if telemetrie.timestamp < ultima_stare["timestamp"]:

                return {
                    "accepted": False,
                    "reason": "outdated_state"
                }

        # Inregistram nonce-ul acceptat
        self.used_nonces[identificator] = (
            telemetrie.timestamp + self.max_age
        )

        # Salvam ultima stare verificata
        self.last_verified_states[id_antena] = {
            "tower_id": id_antena,
            "status": telemetrie.status,
            "timestamp": telemetrie.timestamp,
            "verified_at": timp_curent
        }

        return {
            "accepted": True,
            "reason": "verified",
            "state": self.last_verified_states[id_antena].copy()
        }


    # Returnam copii ale evenimentelor in ordinea inregistrarii
    def get_events(self):

        with self.lock:

            return [eveniment.copy() for eveniment in self._events]


    # Returnam ultima stare verificata a unei antene
    def get_last_verified_state(self, id_antena):

        with self.lock:

            stare = self.last_verified_states.get(id_antena)

            if stare is None:
                return None

            return stare.copy()
