from sqlalchemy.dialects import mysql
from sqlalchemy.schema import CreateIndex, CreateTable

import db.models.tables  # noqa: F401 - registers all legacy mappings
from db.models.base import Base

EXPECTED_TABLES = {
    "admin",
    "affiliates",
    "app",
    "botsaz",
    "cancel_service",
    "card_number",
    "category",
    "channels",
    "config",
    "departman",
    "discount",
    "discountsell",
    "giftcodeconsumed",
    "help",
    "invoice",
    "logs_api",
    "manualsell",
    "marzban_panel",
    "payment_report",
    "product",
    "reagent_report",
    "requestagent",
    "service_other",
    "support_message",
    "user",
    "wheel_list",
}


def test_models_map_existing_tables_without_schema_creation() -> None:
    assert set(Base.metadata.tables) == EXPECTED_TABLES


def test_legacy_mysql_ddl_compiles() -> None:
    dialect = mysql.dialect()
    for table in Base.metadata.sorted_tables:
        str(CreateTable(table).compile(dialect=dialect))
        for index in table.indexes:
            str(CreateIndex(index).compile(dialect=dialect))


def test_legacy_names_and_payment_link_constraints() -> None:
    user_columns = set(Base.metadata.tables["user"].columns.keys())
    assert {
        "Balance",
        "User_Status",
        "Processing_value_tow",
        "low_balance_alert_sent",
    } <= user_columns
    assert "id_payment" in Base.metadata.tables["invoice"].columns
    assert "id_payment" in Base.metadata.tables["service_other"].columns
    assert Base.metadata.tables["invoice"].c.id_payment.foreign_keys
