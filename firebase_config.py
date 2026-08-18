import json
import os

import firebase_admin
from firebase_admin import credentials, firestore


def _init_firebase():

    if firebase_admin._apps:
        return firestore.client()

    raw_json = os.environ.get(
        "FIREBASE_SERVICE_ACCOUNT_JSON"
    )

    if not raw_json:
        raise RuntimeError(
            "FIREBASE_SERVICE_ACCOUNT_JSON is not set."
        )

    raw_json = raw_json.strip()

    try:

        service_account_info = json.loads(
            raw_json
        )

    except json.JSONDecodeError as exc:

        raise RuntimeError(
            "FIREBASE_SERVICE_ACCOUNT_JSON is not valid JSON. "
            "Copy the complete Firebase service-account JSON "
            "without manually changing the private_key."
        ) from exc

    if not isinstance(
        service_account_info,
        dict
    ):

        raise RuntimeError(
            "FIREBASE_SERVICE_ACCOUNT_JSON must contain a JSON object."
        )

    required_fields = [
        "type",
        "project_id",
        "private_key",
        "client_email",
    ]

    missing = [
        field
        for field in required_fields
        if not service_account_info.get(field)
    ]

    if missing:

        raise RuntimeError(
            "Firebase service-account JSON is missing: "
            + ", ".join(missing)
        )

    try:

        cred = credentials.Certificate(
            service_account_info
        )

        firebase_admin.initialize_app(
            cred
        )

        return firestore.client()

    except Exception as exc:

        raise RuntimeError(
            f"Firebase initialization failed: {exc}"
        ) from exc


db = _init_firebase()