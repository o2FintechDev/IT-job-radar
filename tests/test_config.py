from sqlalchemy.engine import make_url

from app.config import Settings


def test_database_url_escapes_special_characters_in_password():
    settings = Settings(
        _env_file=None,
        postgres_user="jobradar",
        postgres_password="p@ss:w/rd#1",
        postgres_host="db",
        postgres_port=5432,
        postgres_db="jobradar",
    )

    url = make_url(settings.database_url)

    assert url.password == "p@ss:w/rd#1"
    assert url.host == "db"
    assert url.port == 5432
    assert url.database == "jobradar"
