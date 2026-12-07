"""Pruebas unitarias y de integración agregadas por el estudiante."""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from app.store import store

from .conftest import graphql
from .test_visible import ACCOUNTS, CREATE, SERIES


def test_single_day_series_excludes_future_transactions_and_keeps_decimal_precision(
    client: TestClient,
) -> None:
    """Un período de un día excluye movimientos posteriores y conserva precisión Decimal."""
    for idx, amount in enumerate(("0.10", "0.20"), start=1):
        created = graphql(
            client,
            "admin-empresa-a",
            CREATE,
            {
                "input": {
                    "accountId": "account-a-bank",
                    "transactionDate": "2026-11-02",
                    "transactionType": "INCOME",
                    "amount": amount,
                    "idempotencyKey": f"student-dec-{idx}",
                }
            },
        )
        assert "errors" not in created

    future = graphql(
        client,
        "admin-empresa-a",
        CREATE,
        {
            "input": {
                "accountId": "account-a-bank",
                "transactionDate": "2026-11-05",
                "transactionType": "INCOME",
                "amount": "500.00",
                "idempotencyKey": "student-future-1",
            }
        },
    )
    assert "errors" not in future

    payload = graphql(
        client,
        "admin-empresa-a",
        SERIES,
        {
            "accountId": "account-a-bank",
            "fromDate": "2026-11-02",
            "toDate": "2026-11-02",
        },
    )
    assert "errors" not in payload
    series = payload["data"]["accountFinancialSeries"]
    assert series["openingBalance"] == "1500.00"
    assert series["closingBalance"] == "1400.30"
    assert series["points"] == [
        {
            "date": "2026-11-02",
            "totalIncome": "0.30",
            "totalExpense": "100.00",
            "net": "-99.70",
            "balance": "1400.30",
        }
    ]


def test_mutation_rejects_foreign_or_inactive_accounts_and_unprivileged_sessions(
    client: TestClient,
) -> None:
    """Las mutaciones aplican aislamiento entre empresas y los tokens sin permisos o inválidos son rechazados."""
    initial_count = len(store.transactions)

    foreign = graphql(
        client,
        "admin-empresa-a",
        CREATE,
        {
            "input": {
                "accountId": "account-b-private",
                "transactionDate": "2026-11-07",
                "transactionType": "EXPENSE",
                "amount": "50.00",
                "idempotencyKey": "student-foreign-mut",
            }
        },
    )
    assert foreign["data"] is None
    assert foreign["errors"][0]["message"] == "Cuenta no disponible"
    assert "Cuenta privada" not in json.dumps(foreign, ensure_ascii=False)

    inactive = graphql(
        client,
        "admin-empresa-a",
        CREATE,
        {
            "input": {
                "accountId": "account-a-closed",
                "transactionDate": "2026-11-07",
                "transactionType": "INCOME",
                "amount": "50.00",
                "idempotencyKey": "student-inactive-mut",
            }
        },
    )
    assert inactive["data"] is None
    assert inactive["errors"][0]["message"] == "Cuenta no disponible"
    assert len(store.transactions) == initial_count

    no_perms_accounts = graphql(client, "sin-lectura-empresa-a", ACCOUNTS)
    assert no_perms_accounts["data"] is None
    assert no_perms_accounts["errors"][0]["message"] == "Permiso insuficiente"

    no_perms_series = graphql(
        client,
        "sin-lectura-empresa-a",
        SERIES,
        {
            "accountId": "account-a-bank",
            "fromDate": "2026-11-01",
            "toDate": "2026-11-07",
        },
    )
    assert no_perms_series["data"] is None
    assert no_perms_series["errors"][0]["message"] == "Permiso insuficiente"

    invalid_token = graphql(client, "token-inexistente", ACCOUNTS)
    assert invalid_token["data"] is None
    assert invalid_token["errors"][0]["message"] == "No autorizado"


def test_idempotency_normalizes_equivalent_retries_rejects_date_mismatch_and_allows_distinct_keys(
    client: TestClient,
) -> None:
    """Reintentos normalizados equivalentes devuelven el mismo ID, distinto dato falla y distinta llave crea otra fila."""
    first = graphql(
        client,
        "admin-empresa-a",
        CREATE,
        {
            "input": {
                "accountId": "account-a-cash",
                "transactionDate": "2026-11-07",
                "transactionType": "income",
                "amount": "40",
                "idempotencyKey": "  student-norm-key  ",
            }
        },
    )
    retry = graphql(
        client,
        "admin-empresa-a",
        CREATE,
        {
            "input": {
                "accountId": "account-a-cash",
                "transactionDate": "2026-11-07",
                "transactionType": "INCOME",
                "amount": "40.00",
                "idempotencyKey": "student-norm-key",
            }
        },
    )
    assert "errors" not in first
    assert "errors" not in retry
    assert first["data"]["createTransaction"]["id"] == retry["data"]["createTransaction"]["id"]
    assert first["data"]["createTransaction"]["amount"] == "40.00"

    mismatch_date = graphql(
        client,
        "admin-empresa-a",
        CREATE,
        {
            "input": {
                "accountId": "account-a-cash",
                "transactionDate": "2026-11-08",
                "transactionType": "INCOME",
                "amount": "40.00",
                "idempotencyKey": "student-norm-key",
            }
        },
    )
    assert mismatch_date["data"] is None
    assert "otros datos" in mismatch_date["errors"][0]["message"].lower()

    distinct = graphql(
        client,
        "admin-empresa-a",
        CREATE,
        {
            "input": {
                "accountId": "account-a-cash",
                "transactionDate": "2026-11-07",
                "transactionType": "INCOME",
                "amount": "40.00",
                "idempotencyKey": "student-distinct-key",
            }
        },
    )
    assert "errors" not in distinct
    assert distinct["data"]["createTransaction"]["id"] != first["data"]["createTransaction"]["id"]
    assert sum(tx.idempotency_key == "student-norm-key" for tx in store.transactions) == 1
    assert sum(tx.idempotency_key == "student-distinct-key" for tx in store.transactions) == 1
