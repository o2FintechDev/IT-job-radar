from alembic import command
from sqlalchemy import inspect

from tests.test_db_models import EXPECTED_TABLES


def test_models_and_migrations_are_in_sync(test_engine, alembic_config):
    """Échoue si un modèle a changé sans migration correspondante."""
    with test_engine.connect() as connection:
        alembic_config.attributes["connection"] = connection
        command.check(alembic_config)


def test_migrations_are_reversible(test_engine, alembic_config):
    """upgrade head -> downgrade base -> upgrade head, dans une transaction annulée à la fin."""
    with test_engine.connect() as connection:
        transaction = connection.begin()
        alembic_config.attributes["connection"] = connection
        try:
            command.downgrade(alembic_config, "base")
            assert set(inspect(connection).get_table_names()) == {"alembic_version"}

            command.upgrade(alembic_config, "head")
            assert EXPECTED_TABLES <= set(inspect(connection).get_table_names())
        finally:
            transaction.rollback()
