"""Research from the screen (#88): a job runs research_fund in the background, keeps the outcome."""

from datetime import date

import pytest
from sqlalchemy.orm import Session, sessionmaker

from app.main import app
from app.research import ResearchRunner, get_research_runner
from research.chain import Outcome
from storage import research_jobs
from storage.models import JobState
from storage.objects import ObjectStore
from tests.conftest import BUCKET
from tests.research.test_chain import LAST_WEEK, RAW, FakeKap, pdf

pytestmark = pytest.mark.skipif(not RAW.is_dir(), reason="data/raw/ is not in this checkout")


@pytest.fixture
def kap() -> FakeKap:
    fake = FakeKap()
    fake.add("IRF", pdf("IRF"), LAST_WEEK)
    fake.add("ICH", pdf("ICH"), LAST_WEEK)
    return fake


@pytest.fixture
def runner(session_factory: sessionmaker[Session], s3, kap) -> ResearchRunner:
    """The real chain on a fake KAP. TestClient runs background tasks before it returns."""
    value = ResearchRunner(
        sessions=session_factory,
        store=ObjectStore(s3, BUCKET),
        kap=lambda: kap,
        llm=lambda: None,
        recordings=list,
        known_files=dict,
    )
    app.dependency_overrides[get_research_runner] = lambda: value
    yield value
    app.dependency_overrides.pop(get_research_runner, None)


def test_a_research_runs_to_its_end_and_keeps_each_funds_outcome(client, runner) -> None:
    started = client.post("/funds/IRF/research")

    assert started.status_code == 202
    job_id = started.json()["id"]
    assert started.json()["state"] == "queued"

    job = client.get(f"/research/{job_id}").json()
    assert job["state"] == "done"
    assert job["started_at"] and job["finished_at"] and job["error"] is None
    result = job["result"]
    assert result["reference_date"] == "2026-10-02"
    outcomes = {step["fund_code"]: step["outcome"] for step in result["steps"]}
    assert outcomes["IRF"] == outcomes["ICH"] == Outcome.OK
    assert outcomes["BGP"] == Outcome.NO_REPORT  # the fake KAP lists nothing for it
    irf = result["steps"][0]
    assert irf["fund_code"] == "IRF" and irf["weight"] == 1.0
    assert irf["document_id"] and irf["extraction_run_id"] and irf["new"] is True
    assert irf["kap_url"].endswith(str(irf_index(runner)))
    stages = [(entry["fund_code"], entry["stage"]) for entry in job["progress"]]
    assert stages[:2] == [("IRF", "listing"), ("IRF", "downloading")]
    assert ("ICH", "extracting") in stages


def irf_index(runner: ResearchRunner) -> int:
    return runner.kap().listing["IRF"][0].disclosure_index


def test_the_researched_fund_opens_on_the_exposure_screen(client, runner) -> None:
    client.post("/funds/IRF/research")

    exposure = client.get("/funds/IRF/exposure")

    assert exposure.status_code == 200
    assert exposure.json()["reference_date"] == "2026-10-02"


def test_a_second_start_returns_the_active_job_and_another_fund_waits(
    client, runner, session_factory
) -> None:
    with session_factory() as session:
        active, _ = research_jobs.create_job(session, "IRF", None)

    same = client.post("/funds/IRF/research")
    other = client.post("/funds/GTM/research")
    other_date = client.post("/funds/IRF/research", params={"as_of": "2026-09-30"})

    assert same.status_code == 200 and same.json()["id"] == active.id
    assert other.status_code == 409
    assert f"research {active.id} for IRF is queued" in other.json()["detail"]
    assert other_date.status_code == 409
    assert len(client.get("/research").json()) == 1  # nothing new was queued


def test_as_of_is_passed_on_to_the_research(client, runner, kap) -> None:
    job = client.post("/funds/IRF/research", params={"as_of": "2026-10-02"}).json()

    done = client.get(f"/research/{job['id']}").json()

    assert done["as_of"] == "2026-10-02"
    assert done["result"]["reference_date"] == "2026-10-02"


def test_a_crash_ends_the_job_as_failed_with_the_reason(client, runner, kap) -> None:
    def broken():
        raise RuntimeError("no network")

    runner.kap = broken

    job = client.post("/funds/IRF/research").json()
    failed = client.get(f"/research/{job['id']}").json()

    assert failed["state"] == "failed"
    assert failed["error"] == "RuntimeError: no network"
    assert client.post("/funds/IRF/research").status_code == 202  # the next one can start


def test_jobs_left_running_by_a_restart_are_marked_failed(session_factory) -> None:
    with session_factory() as session:
        running, _ = research_jobs.create_job(session, "IRF", date(2026, 9, 30))
        research_jobs.mark_running(session, running.id)

        assert research_jobs.fail_interrupted(session) == 1

        job = research_jobs.get_job(session, running.id)
        session.refresh(job)
        assert job.state is JobState.FAILED
        assert "start it again" in job.error
        assert research_jobs.active_job(session) is None


def test_listing_and_missing_jobs(client, runner) -> None:
    client.post("/funds/IRF/research")

    assert [job["fund_code"] for job in client.get("/research?fund_code=IRF").json()] == ["IRF"]
    assert client.get("/research?fund_code=GTM").json() == []
    assert client.get("/research/999").status_code == 404


def test_the_tree_fills_in_while_the_research_runs(client, runner, monkeypatch) -> None:
    """#89, #77: each fund's outcome is on the job as soon as it is known, heaviest first."""
    saved: list[dict] = []
    real = research_jobs.save_partial

    def record(session, job_id, result):
        saved.append(result)
        real(session, job_id, result)

    monkeypatch.setattr(research_jobs, "save_partial", record)

    job = client.post("/funds/IRF/research").json()
    done = client.get(f"/research/{job['id']}").json()

    assert saved, "no step was saved while the job ran"
    first = saved[0]
    assert [step["fund_code"] for step in first["steps"]] == ["IRF"]
    assert first["reference_date"] == "2026-10-02"
    assert [len(partial["steps"]) for partial in saved] == list(range(1, len(saved) + 1))
    weights = [step["weight"] for step in saved[-1]["steps"]]
    assert weights == sorted(weights, reverse=True)  # heaviest fund first
    assert [s["fund_code"] for s in saved[-1]["steps"]] == [
        s["fund_code"] for s in done["result"]["steps"]
    ][: len(saved[-1]["steps"])]
