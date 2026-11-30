-- For the local Docker test stand only. Run as cyclone_admin.
-- Existing grants are insufficient because the invoker functions SET id/cic_id.
-- These grants also permit direct SQL changes to those columns by cyclone_app;
-- the desktop application itself still rejects attempts to edit identifiers.
GRANT UPDATE (id) ON ciclones.cic TO cyclone_app;
GRANT UPDATE (id, cic_id) ON ciclones.cic_property TO cyclone_app;
GRANT EXECUTE ON FUNCTION ciclones.cic_update(integer, integer, text, text, integer, integer) TO cyclone_app;
GRANT EXECUTE ON FUNCTION ciclones.cic_property_update(integer, integer, integer, timestamp without time zone, text, double precision, double precision, character varying, double precision, double precision, double precision, double precision, double precision, text) TO cyclone_app;
