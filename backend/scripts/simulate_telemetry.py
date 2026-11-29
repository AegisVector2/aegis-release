import json
import os
import time

from uuid import uuid4

import httpx

from models import Scenario, Telemetry, Tower
from services.trust import sign_telemetry


def create_telemetry(antena: Tower, cheie: bytes, timestamp: int):

    mesaj = Telemetry(
        tower_id=antena.id,
        status=antena.status,
        timestamp=timestamp,
        nonce=uuid4().hex,
        signature="placeholder"
    )

    mesaj.signature = sign_telemetry(mesaj, cheie)

    return mesaj


def check_telemetry(client, mesaj, verificare, acceptat, motiv):

    raspuns = client.post(
        "/api/trust/telemetry",
        json=mesaj.model_dump()
    )
    raspuns.raise_for_status()
    rezultat = raspuns.json()

    corect = (
        isinstance(rezultat, dict)
        and rezultat.get("accepted") is acceptat
        and rezultat.get("reason") == motiv
    )

    # Afisam numai rezultatele asteptate, fara continut arbitrar de la server.
    stare = "OK" if corect else "rezultat neasteptat"
    print(f"{verificare} ({mesaj.tower_id}): {motiv} - {stare}")

    return corect


def simulate_telemetry(client, chei):

    raspuns = client.get("/api/scenario")
    raspuns.raise_for_status()
    scenariu = Scenario.model_validate_json(raspuns.content)

    antene = [antena for antena in scenariu.towers if antena.id in chei]

    if not antene:
        print("Nicio antena din scenariu nu are cheie configurata.")
        return 1

    succes = True
    mesaj_replay = None

    for antena in antene:

        mesaj = create_telemetry(
            antena, chei[antena.id], int(time.time())
        )
        verificat = check_telemetry(client, mesaj, "Valid", True, "verified")
        succes &= verificat

        if verificat and mesaj_replay is None:
            mesaj_replay = mesaj

    if mesaj_replay is None:
        print("Replay omis deoarece niciun mesaj valid nu a fost acceptat.")
    else:
        succes &= check_telemetry(
            client, mesaj_replay, "Replay", False, "replay_detected"
        )

    antena = antene[0]
    cheie = chei[antena.id]
    timp_curent = int(time.time())

    mesaj_invalid = create_telemetry(antena, cheie, timp_curent)
    mesaj_invalid.signature = "invalid"
    succes &= check_telemetry(
        client, mesaj_invalid, "Semnatura invalida", False, "invalid_signature"
    )

    # Trust accepta mesaje cu o vechime de cel mult 300 de secunde.
    mesaj_expirat = create_telemetry(antena, cheie, timp_curent - 600)
    succes &= check_telemetry(
        client, mesaj_expirat, "Timestamp expirat", False, "expired_timestamp"
    )

    return 0 if succes else 1


def main(transport=None):

    try:
        configuratie = json.loads(os.getenv("AEGIS_TRUST_KEYS", "{}"))
    except ValueError:
        print("AEGIS_TRUST_KEYS trebuie sa contina un obiect JSON valid.")
        return 1

    if not isinstance(configuratie, dict) or not configuratie or any(
        not isinstance(cheie, str) or not cheie
        for cheie in configuratie.values()
    ):
        print("Configurati AEGIS_TRUST_KEYS cu chei text nevide pentru antene.")
        return 1

    url = os.getenv("AEGIS_API_URL", "http://127.0.0.1:8000")

    try:
        chei = {
            id_antena: cheie.encode("utf-8")
            for id_antena, cheie in configuratie.items()
        }
        with httpx.Client(base_url=url, transport=transport) as client:
            return simulate_telemetry(client, chei)
    except httpx.HTTPStatusError as eroare:
        print(f"API-ul a returnat HTTP {eroare.response.status_code}.")
    except (httpx.RequestError, httpx.InvalidURL):
        print("Cererea catre API a esuat. Verificati AEGIS_API_URL si serverul.")
    except ValueError:
        print("Datele primite de la API sau configuratia sunt invalide.")

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
