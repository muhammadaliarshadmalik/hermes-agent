"""Deleting a session also removes its durable review snapshot."""

from agent.review_jobs import ReviewJobs
from hermes_state import SessionDB


def test_deleting_session_purges_only_its_review_jobs(tmp_path):
    queue = ReviewJobs(tmp_path)
    with SessionDB(db_path=tmp_path / "state.db") as db:
        jobs = {}
        for session_id in ("delete", "keep"):
            db.create_session(session_id, source="cli")
            jobs[session_id] = queue.enqueue(
                session_id, "scope", [{"role": "user", "content": "review this turn"}],
                True, False, {}, {}, "idle",
            )
        assert db.delete_session("delete")
        assert queue.get(jobs["delete"], snapshot=True) is None
        assert queue.get(jobs["keep"], snapshot=True) is not None
