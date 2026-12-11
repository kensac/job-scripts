from api import db
from api.board import visibility
from tests.factories.jobs import make_job, upload
from tests.factories.users import make_user


def test_scope_tracks_visibility_changes_and_matches_personal_reads():
    owners = [make_user(), make_user()]
    jobs = [make_job() for _ in range(4)]
    upload(jobs[0], owners[0])
    db.execute(
        "INSERT INTO user_jobs(user_id,job_id,status) VALUES (%s,%s,'Applied')",
        (owners[1], jobs[1]),
    )
    db.execute("INSERT INTO user_jobs(user_id,job_id) VALUES (%s,%s)", (owners[0], jobs[2]))
    db.execute("INSERT INTO board_visible(user_id,job_id) VALUES (%s,%s)", (owners[1], jobs[3]))

    def check(expected):
        actual = {r["id"] for r in db.query(visibility.across_users("j.id"))}
        individual = {
            r["id"]
            for uid in owners
            for r in db.query(visibility.FAST.format(columns="j.id", extra=""), {"uid": uid})
        }
        assert actual == individual == set(expected)

    check([jobs[0], jobs[1], jobs[3]])
    db.execute("INSERT INTO board_visible(user_id,job_id) VALUES (%s,%s)", (owners[0], jobs[2]))
    check(jobs)
    db.execute("DELETE FROM board_visible WHERE job_id=%s", (jobs[3],))
    check(jobs[:3])
