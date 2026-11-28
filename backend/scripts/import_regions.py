"""Import controlat. Rulare din backend cu python -m scripts.import_regions."""

import argparse
import hashlib
import json
from pathlib import Path
from tempfile import NamedTemporaryFile
from zipfile import BadZipFile, ZipFile

from services import regions


def _encode(document):
    return (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def _prepare(regiune, arhiva):
    fisiere = {}
    for strat in regions._LAYERS:
        nume = regions._layer_filename(regiune, strat)
        fisiere[nume] = f"site_export/{nume}"
    for nume in regions._SOURCES:
        fisiere[f"sources/{nume}"] = f"site_export/{nume}"

    continuturi = {}
    dovezi = {}
    with ZipFile(arhiva) as zip_arhiva:
        membri = zip_arhiva.namelist()
        for cale, membru in fisiere.items():
            if membri.count(membru) != 1:
                raise ValueError(f"{arhiva.name}: membru lipsa sau duplicat: {membru}")
            continut = zip_arhiva.read(membru)
            continuturi[cale] = continut
            dovezi[cale] = {
                "stored_in_region": regions._storage_region(regiune, cale),
                "zip_member": membru,
                "sha256": hashlib.sha256(continut).hexdigest(),
                "size_bytes": len(continut),
            }

    straturi = {}
    for strat in regions._LAYERS:
        nume = regions._layer_filename(regiune, strat)
        _, straturi[strat] = regions._inspect_layer(regiune, strat, continuturi[nume])
    continuturi["manifest.json"] = _encode(
        regions._build_manifest(regiune, arhiva.name, continuturi, straturi)
    )
    continuturi["provenance.json"] = _encode({
        "schema_version": 1, "source_archive": arhiva.name, "files": dovezi,
    })
    return continuturi


def _already_present(cale, continut):
    try:
        existent = cale.read_bytes()
    except FileNotFoundError:
        return False
    if existent != continut:
        raise ValueError(f"fisier existent diferit: {cale}")
    return True


def _install(cale, continut):
    cale.parent.mkdir(parents=True, exist_ok=True)
    # Publica un fisier complet, exclusiv, fara a inlocui o destinatie existenta.
    with NamedTemporaryFile(dir=cale.parent) as temporar:
        temporar.write(continut)
        temporar.flush()
        Path(temporar.name).chmod(0o644)
        try:
            cale.hardlink_to(temporar.name)
        except FileExistsError:
            if not _already_present(cale, continut):
                raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("galati", type=Path, help="arhiva ZIP Galati")
    parser.add_argument("grecia", type=Path, help="arhiva ZIP Grecia")
    argumente = parser.parse_args()

    try:
        plan = {}
        for regiune in regions._REGIONS:
            for nume, continut in _prepare(regiune, getattr(argumente, regiune)).items():
                stocare = regions._storage_region(regiune, nume)
                cale = regions._regional_path(stocare, nume)
                if cale in plan and plan[cale] != continut:
                    raise ValueError(f"sursele comune din arhive difera: {nume}")
                if not _already_present(cale, continut):
                    plan[cale] = continut
        for cale, continut in plan.items():
            _install(cale, continut)
        regions.validate_regional_data()
    except (BadZipFile, OSError, ValueError, KeyError, TypeError) as eroare:
        parser.exit(1, f"Import esuat: {eroare}\n")
    print(f"Import verificat SHA-256. Fisiere noi: {len(plan)}.")


if __name__ == "__main__":
    main()
