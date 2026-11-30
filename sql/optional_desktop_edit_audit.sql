-- OPTIONAL migration. Execute once, as a trusted database owner, only
-- after reviewing permissions and retention policy on a TEST database.
-- Not applied by the desktop engine. Existing business triggers are untouched.
BEGIN;

CREATE TABLE ciclones.desktop_edit_audit (
    audit_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    changed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    db_actor text NOT NULL,
    table_name text NOT NULL,
    record_id integer NOT NULL,
    old_record jsonb NOT NULL,
    new_record jsonb NOT NULL
);

REVOKE ALL ON TABLE ciclones.desktop_edit_audit FROM PUBLIC;

CREATE FUNCTION ciclones.desktop_edit_audit_update()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER
SET search_path = pg_catalog, pg_temp
AS $$
BEGIN
    -- The existing observation trigger touches the parent dtu. Do not
    -- duplicate that purely technical update in the business audit.
    IF TG_TABLE_NAME = 'cic' AND
       (to_jsonb(OLD) - 'dtu') = (to_jsonb(NEW) - 'dtu') THEN
        RETURN NEW;
    END IF;
    IF to_jsonb(OLD) IS DISTINCT FROM to_jsonb(NEW) THEN
        INSERT INTO ciclones.desktop_edit_audit
            (db_actor, table_name, record_id, old_record, new_record)
        VALUES (session_user, TG_TABLE_NAME, NEW.id, to_jsonb(OLD), to_jsonb(NEW));
    END IF;
    RETURN NEW;
END;
$$;

REVOKE ALL ON FUNCTION ciclones.desktop_edit_audit_update() FROM PUBLIC;

CREATE TRIGGER desktop_edit_audit_observation
AFTER UPDATE ON ciclones.cic_property
FOR EACH ROW EXECUTE FUNCTION ciclones.desktop_edit_audit_update();

CREATE TRIGGER desktop_edit_audit_cyclone
AFTER UPDATE ON ciclones.cic
FOR EACH ROW EXECUTE FUNCTION ciclones.desktop_edit_audit_update();

COMMIT;
