"""tenancies: allow deleting draft tenancies only

Revision ID: 0007
Revises: 0006
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("GRANT DELETE ON tenancies TO app_user")
    op.execute(
        """
        CREATE FUNCTION tenancies_only_draft_delete() RETURNS trigger
          LANGUAGE plpgsql AS $fn$
        BEGIN
          IF OLD.status <> 'draft' THEN
            RAISE EXCEPTION 'Only a draft tenancy can be deleted'
              USING ERRCODE = 'check_violation';
          END IF;
          RETURN OLD;
        END
        $fn$
        """
    )
    op.execute(
        """
        CREATE TRIGGER tenancies_only_draft_delete BEFORE DELETE ON tenancies
          FOR EACH ROW EXECUTE FUNCTION tenancies_only_draft_delete()
        """
    )

    # Without this, app_user could reset status to 'draft' and then delete the tenancy.
    op.execute(
        """
        CREATE FUNCTION tenancies_status_change() RETURNS trigger
          LANGUAGE plpgsql AS $fn$
        BEGIN
          IF (OLD.status, NEW.status) NOT IN (('draft', 'active'), ('active', 'ended')) THEN
            RAISE EXCEPTION 'Invalid tenancy status change' USING ERRCODE = 'check_violation';
          END IF;
          RETURN NEW;
        END
        $fn$
        """
    )
    op.execute(
        """
        CREATE TRIGGER tenancies_status_change BEFORE UPDATE OF status ON tenancies
          FOR EACH ROW WHEN (OLD.status IS DISTINCT FROM NEW.status)
          EXECUTE FUNCTION tenancies_status_change()
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER tenancies_status_change ON tenancies")
    op.execute("DROP FUNCTION tenancies_status_change()")
    op.execute("DROP TRIGGER tenancies_only_draft_delete ON tenancies")
    op.execute("DROP FUNCTION tenancies_only_draft_delete()")
    op.execute("REVOKE DELETE ON tenancies FROM app_user")
