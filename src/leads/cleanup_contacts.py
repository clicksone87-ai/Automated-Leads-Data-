"""Permanently remove contactless active leads while preserving source exclusions."""

from sqlalchemy import text

from leads.contact import CONTACT_SQL, PHONE_SQL
from leads.db import lock_leads, session_scope
from leads.workspace import read, save


def remove_contactless(batch_size: int = 3000) -> int:
    progress_key = "contactless_cleanup"
    whatsapp = PHONE_SQL.replace("phone_e164", "whatsapp_number")
    while True:
        with session_scope() as db:
            lock_leads(db)
            progress = read(db, progress_key)
            after = progress.get("after")
            total = int(progress.get("removed", 0))
            # Page all IDs so sparse matches and restarts do not rescan the same prefix.
            clause = "WHERE lead_id > :after" if after is not None else ""
            page = list(
                db.scalars(
                    text(f"SELECT lead_id FROM leads {clause} ORDER BY lead_id LIMIT :size"),
                    {"after": after, "size": batch_size},
                )
            )
            if not page:
                save(db, progress_key, {})
                return total
            keys = list(
                db.scalars(
                    text(f"""
                SELECT lead_id FROM leads l WHERE lead_id = ANY(:page)
                AND status='active' AND deleted_at IS NULL
                AND ({CONTACT_SQL} OR {whatsapp}) IS NOT TRUE
                AND NOT EXISTS (SELECT FROM outreach o WHERE o.lead_id=l.lead_id)
                AND NOT EXISTS (SELECT FROM suppression s WHERE s.email_or_phone IN
                    (lower(l.email),l.phone_e164,l.whatsapp_number,split_part(lower(l.email),'@',2)))
                FOR UPDATE
            """),
                    {"page": page},
                )
            )
            if keys:
                db.execute(
                    text("""
                    INSERT INTO import_exclusions(source,record_key)
                    SELECT 'lead_id', lead_id FROM leads WHERE lead_id=ANY(:keys)
                    UNION ALL SELECT source,source_record_id FROM lead_sources
                    WHERE lead_id=ANY(:keys) ON CONFLICT DO NOTHING
                """),
                    {"keys": keys},
                )
                db.execute(
                    text("DELETE FROM leads WHERE lead_id=ANY(:keys)"), {"keys": keys}
                )
                total += len(keys)
            save(db, progress_key, {"after": page[-1], "removed": total})
        if keys:
            print(f"Removed {total} contactless businesses", flush=True)


if __name__ == "__main__":
    print(f"Completed: {remove_contactless()} removed.", flush=True)
