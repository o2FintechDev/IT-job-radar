import pytest

from app.ingestion.bpce_opendata import BpceOpenDataSource
from app.ingestion.job_boards import JobBoardSource
from app.ingestion.registry import build_source, load_configs
from app.ingestion.sample_source import SampleSource
from app.ingestion.smartrecruiters import SmartRecruitersSource
from app.ingestion.talentsoft_rss import TalentsoftRssSource
from app.jobs.sync_jobs import select_sources


def test_project_companies_file_is_valid():
    configs = load_configs()
    keys = {config.key for config in configs}

    assert {"service_public", "scalian", "bpce", "mistral_ai"} <= keys
    for config in configs:
        build_source(config)  # aucune entrée ne doit être inconstructible


def test_build_source_picks_the_right_connector():
    by_key = {config.key: build_source(config) for config in load_configs()}

    assert isinstance(by_key["scalian"], SmartRecruitersSource)
    assert isinstance(by_key["mistral_ai"], JobBoardSource)
    assert isinstance(by_key["bpce"], BpceOpenDataSource)
    public = by_key["service_public"]
    assert isinstance(public, TalentsoftRssSource)
    assert public.prefiltered_it
    assert not by_key["scalian"].prefiltered_it


def write_yaml(tmp_path, content: str):
    path = tmp_path / "companies.yaml"
    path.write_text(content, encoding="utf-8")
    return path


def test_invalid_configs_are_rejected(tmp_path):
    with pytest.raises(ValueError, match="ats inconnu"):
        load_configs(write_yaml(tmp_path, "sources:\n  - {key: a, name: A, ats: workday}\n"))
    with pytest.raises(ValueError, match="board"):
        load_configs(write_yaml(tmp_path, "sources:\n  - {key: a, name: A, ats: lever}\n"))
    duplicated = (
        "sources:\n  - {key: a, name: A, ats: bpce_opendata}\n"
        "  - {key: a, name: B, ats: bpce_opendata}\n"
    )
    with pytest.raises(ValueError, match="double"):
        load_configs(write_yaml(tmp_path, duplicated))


def test_select_sources_by_key_tag_and_sample():
    configs = load_configs()

    assert [s.name for s in select_sources(configs, source="scalian", tag=None)] == ["scalian"]
    public = select_sources(configs, source=None, tag="public")
    assert [s.name for s in public] == ["service_public"]
    assert isinstance(select_sources(configs, source="sample", tag=None)[0], SampleSource)
    with pytest.raises(SystemExit):
        select_sources(configs, source=None, tag="inexistant")
