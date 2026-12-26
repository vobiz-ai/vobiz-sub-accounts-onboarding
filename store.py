"""Saves customers to a local file. In production, use your database and encrypt each Auth Token."""

import json
import os
from pathlib import Path

PATH = Path("customers.json")


def load():
    return json.loads(PATH.read_text()) if PATH.exists() else {}


def save(customers):
    # Write a new file and swap it in, so a crash can't leave a half-written one.
    temp = PATH.with_name(PATH.name + ".tmp")
    temp.unlink(missing_ok=True)
    with os.fdopen(os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as file:
        json.dump(customers, file, indent=2)
    temp.replace(PATH)
