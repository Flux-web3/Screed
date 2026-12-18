from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
import pytest

from screed_api.db.base import Base
from screed_api.models import Company, Job, JobSource, Source


@pytest.fixture()
def session():
    engine = create_engine("sqlite+pysqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as db_session:
        yield db_session
    engine.dispose()


def test_catalogue_entities_can_be_persisted(session: Session) -> None:
    source = Source(source_key="example_board", display_name="Example Board")
    company = Company(name="Example Ltd", normalized_name="example ltd")
    session.add_all([source, company])
    session.flush()

    job = Job(
        company_id=company.id,
        title="Product Manager",
        canonical_url="https://jobs.example.test/role/123",
    )
    session.add(job)
    session.flush()

    source_listing = JobSource(
        job_id=job.id,
        source_id=source.id,
        external_job_id="123",
        canonical_url="https://jobs.example.test/role/123",
        original_url="https://jobs.example.test/role/123?source=board",
    )
    session.add(source_listing)
    session.commit()

    assert session.query(Job).count() == 1
    assert session.query(JobSource).count() == 1


def test_job_salary_range_constraint_rejects_negative_values(session: Session) -> None:
    job = Job(
        title="Invalid salary job",
        canonical_url="https://jobs.example.test/invalid",
        salary_min=-1,
    )
    session.add(job)

    with pytest.raises(IntegrityError):
        session.commit()


def test_source_listing_external_id_is_unique_per_source(session: Session) -> None:
    source = Source(source_key="board", display_name="Board")
    session.add(source)
    session.flush()

    first_job = Job(title="Role One", canonical_url="https://jobs.example.test/one")
    second_job = Job(title="Role Two", canonical_url="https://jobs.example.test/two")
    session.add_all([first_job, second_job])
    session.flush()

    session.add_all(
        [
            JobSource(
                job_id=first_job.id,
                source_id=source.id,
                external_job_id="same-id",
                canonical_url="https://jobs.example.test/one",
                original_url="https://jobs.example.test/one",
            ),
            JobSource(
                job_id=second_job.id,
                source_id=source.id,
                external_job_id="same-id",
                canonical_url="https://jobs.example.test/two",
                original_url="https://jobs.example.test/two",
            ),
        ]
    )

    with pytest.raises(IntegrityError):
        session.commit()


def test_nullable_external_ids_do_not_collide(session: Session) -> None:
    source = Source(source_key="no-ids", display_name="No IDs Board")
    session.add(source)
    session.flush()
    jobs = [
        Job(title=f"Role {index}", canonical_url=f"https://jobs.example.test/{index}")
        for index in range(2)
    ]
    session.add_all(jobs)
    session.flush()
    session.add_all(
        [
            JobSource(
                job_id=job.id,
                source_id=source.id,
                external_job_id=None,
                canonical_url=job.canonical_url,
                original_url=job.canonical_url,
            )
            for job in jobs
        ]
    )
    session.commit()

    assert session.query(JobSource).count() == 2
