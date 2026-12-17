"""Internal lock shared by preparation, publication and future approval writers."""

from app.services.sns_publication import identifier


async def lock_publication_account(connection, account_id):
    """Acquire before preparation/source/request row locks, including absent rows.

    Transaction-local only: never keep this lock across external HTTP. Approval
    writers must use the same account lock before touching an approval row.
    This does not grant approval or decide whether a retry is permitted.
    """
    identifier(account_id)
    await connection.execute(
        "SELECT pg_advisory_xact_lock(hashtextextended('sns_publish:' || $1,0))",
        account_id,
    )
