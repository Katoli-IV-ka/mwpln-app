"""Shared planner fields, edit versions and pending Notion archives."""

from alembic import op

revision = "022"
down_revision = "021"


def upgrade():
    op.execute("""
    ALTER TABLE assistant.tasks
        ADD COLUMN web_id uuid NOT NULL DEFAULT gen_random_uuid(),
        ADD COLUMN version integer NOT NULL DEFAULT 1,
        ADD COLUMN scheduled_start varchar(5) NOT NULL DEFAULT '',
        ADD COLUMN scheduled_end varchar(5) NOT NULL DEFAULT '',
        ADD COLUMN home_block text NOT NULL DEFAULT '',
        ADD COLUMN completed_at timestamptz,
        ADD CONSTRAINT tasks_web_id UNIQUE (user_id, web_id);
    ALTER TABLE assistant.projects
        ADD COLUMN web_id text NOT NULL DEFAULT gen_random_uuid()::text,
        ADD COLUMN color text NOT NULL DEFAULT '#718a72',
        ADD COLUMN description text NOT NULL DEFAULT '',
        ADD COLUMN exclude_stats boolean NOT NULL DEFAULT false,
        ADD CONSTRAINT projects_web_id UNIQUE (user_id, web_id);
    ALTER TABLE assistant.habits
        ADD COLUMN web_id text NOT NULL DEFAULT gen_random_uuid()::text,
        ADD COLUMN version integer NOT NULL DEFAULT 1,
        ADD COLUMN mini_app jsonb NOT NULL DEFAULT '{}',
        ADD CONSTRAINT habits_web_id UNIQUE (user_id, web_id);
    CREATE TABLE assistant.planner_cutover (
        user_id bigint PRIMARY KEY REFERENCES assistant.users(id) ON DELETE CASCADE,
        project_version integer NOT NULL DEFAULT 0,
        inbox jsonb NOT NULL DEFAULT '{}'
    );
    CREATE TABLE assistant.week_goals (
        user_id bigint REFERENCES assistant.users(id) ON DELETE CASCADE,
        week_start date NOT NULL,
        goal text NOT NULL,
        PRIMARY KEY (user_id, week_start)
    );
    CREATE TABLE assistant.block_templates (
        user_id bigint REFERENCES assistant.users(id) ON DELETE CASCADE,
        name text NOT NULL,
        position bigint GENERATED ALWAYS AS IDENTITY,
        PRIMARY KEY (user_id, name)
    );
    CREATE TABLE assistant.notion_archives (
        user_id bigint REFERENCES assistant.users(id) ON DELETE CASCADE,
        config_id integer NOT NULL REFERENCES assistant.notion_configs(id) ON DELETE CASCADE,
        page_id text NOT NULL,
        PRIMARY KEY (user_id, config_id, page_id)
    );
    CREATE FUNCTION assistant.task_web_revision() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF NOT NEW.is_completed THEN
            NEW.completed_at := NULL;
        ELSIF TG_OP = 'INSERT' THEN
            NEW.completed_at := COALESCE(NEW.completed_at, now());
        ELSIF NOT OLD.is_completed THEN
            NEW.completed_at := now();
        END IF;
        IF TG_OP = 'UPDATE' AND
            (NEW.title, NEW.description, NEW.project_id, NEW.due_date, NEW.is_completed,
             NEW.is_archived, NEW.scheduled_start, NEW.scheduled_end, NEW.home_block)
            IS DISTINCT FROM
            (OLD.title, OLD.description, OLD.project_id, OLD.due_date, OLD.is_completed,
             OLD.is_archived, OLD.scheduled_start, OLD.scheduled_end, OLD.home_block) THEN
            NEW.version := OLD.version + 1;
            NEW.updated_at := clock_timestamp();
        END IF;
        RETURN NEW;
    END $$;
    CREATE TRIGGER task_web_revision BEFORE INSERT OR UPDATE ON assistant.tasks
        FOR EACH ROW EXECUTE FUNCTION assistant.task_web_revision();
    CREATE FUNCTION assistant.habit_web_revision() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        IF (to_jsonb(NEW) - 'updated_at') IS DISTINCT FROM (to_jsonb(OLD) - 'updated_at') THEN
            NEW.version := OLD.version + 1;
        END IF;
        RETURN NEW;
    END $$;
    CREATE TRIGGER habit_web_revision BEFORE UPDATE ON assistant.habits
        FOR EACH ROW EXECUTE FUNCTION assistant.habit_web_revision();
    CREATE FUNCTION assistant.project_web_revision() RETURNS trigger LANGUAGE plpgsql AS $$
    BEGIN
        UPDATE assistant.planner_cutover SET project_version = project_version + 1
          WHERE user_id = COALESCE(NEW.user_id, OLD.user_id);
        RETURN NULL;
    END $$;
    CREATE TRIGGER project_web_revision AFTER INSERT OR UPDATE OR DELETE ON assistant.projects
        FOR EACH ROW EXECUTE FUNCTION assistant.project_web_revision();
    """)


def downgrade():
    raise RuntimeError("Restore the database backup to revert the assistant schema")
