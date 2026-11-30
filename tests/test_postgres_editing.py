"""Real PostgreSQL/PostGIS integration checks on an isolated CI database.

Never set CYCLONE_TEST_DSN to a production database. The test refuses to
create fixtures if the ciclones schema already exists.
"""
import os
import unittest
from pathlib import Path

from engine.editing import get_record, update_record, record_version, EditConflict


@unittest.skipUnless(os.getenv("CYCLONE_TEST_DSN"), "requires dedicated PostGIS test database")
class PostgisEditingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import psycopg2
        cls.conn = psycopg2.connect(os.environ["CYCLONE_TEST_DSN"])
        cls.conn.autocommit = True
        try:
            with cls.conn.cursor() as c:
                c.execute("SELECT current_database(), to_regnamespace('ciclones')")
                database, existing = c.fetchone()
                if database != "cyclone_edit_test" or existing is not None:
                    raise RuntimeError("Refusing to initialize a non-empty or non-test database")
                c.execute("""
                    CREATE EXTENSION IF NOT EXISTS postgis;
                    CREATE SCHEMA ciclones;
                    CREATE TABLE ciclones.cic_type (
                        id integer PRIMARY KEY, name_rus varchar NOT NULL, dic_part varchar
                    );
                    INSERT INTO ciclones.cic_type VALUES
                        (3,'Циклон','Тип'), (4,'Антициклон','Тип'),
                        (25,'Нет','Подтип'), (22,'JMA','Источник'), (2,'Тайфун','Стадия'),
                        (16,'УДАЛИТЬ','Тип');
                    CREATE TABLE ciclones.cic (
                        id integer PRIMARY KEY, cic_type_id integer NOT NULL REFERENCES ciclones.cic_type(id),
                        name varchar, info varchar, dti timestamp NOT NULL DEFAULT now(),
                        cic_sub_type_id integer NOT NULL REFERENCES ciclones.cic_type(id),
                        datasource_id integer NOT NULL REFERENCES ciclones.cic_type(id),
                        dtu timestamp NOT NULL DEFAULT now()
                    );
                    CREATE TABLE ciclones.cic_property (
                        id integer PRIMARY KEY, cic_id integer NOT NULL REFERENCES ciclones.cic(id),
                        cic_stage_type_id integer REFERENCES ciclones.cic_type(id),
                        datetime timestamp NOT NULL, coord geography NOT NULL,
                        slp double precision, velocity double precision, wind_max double precision,
                        wind_radius_50_1 double precision, wind_radius_50_2 double precision,
                        wind_radius_30_1 double precision, wind_radius_30_2 double precision,
                        direction_rumb varchar, info varchar, dti timestamp NOT NULL DEFAULT now()
                    );
                    CREATE FUNCTION ciclones.cic_property_after_update_trigger()
                    RETURNS trigger LANGUAGE plpgsql AS $$
                    BEGIN
                        UPDATE ciclones.cic SET dtu=now() WHERE id=NEW.cic_id;
                        RETURN NEW;
                    END;
                    $$;
                    CREATE TRIGGER cic_property_after_update_trigger
                    AFTER UPDATE ON ciclones.cic_property FOR EACH ROW
                    EXECUTE FUNCTION ciclones.cic_property_after_update_trigger();
                    INSERT INTO ciclones.cic(id,cic_type_id,name,cic_sub_type_id,datasource_id)
                    VALUES(7,3,'Test',25,22);
                    INSERT INTO ciclones.cic_property(id,cic_id,datetime,coord,slp)
                    VALUES(42,7,'2026-01-01',ST_SetSRID(ST_MakePoint(140,40),4326)::geography,980);
                    UPDATE ciclones.cic_property SET
                        wind_radius_50_1=101, wind_radius_30_1=202,
                        wind_radius_50_2=303, wind_radius_30_2=404,
                        velocity=21.5, direction_rumb='NE', wind_max=33
                    WHERE id=42;
                """)
                c.execute((Path(__file__).resolve().parents[1] /
                           "sql" / "test_update_functions.sql").read_text(encoding="utf-8"))
                c.execute((Path(__file__).resolve().parents[1] /
                           "sql" / "optional_desktop_edit_audit.sql").read_text(encoding="utf-8"))
            cls.conn.autocommit = False
        except BaseException:
            cls.conn.close()
            raise

    @classmethod
    def tearDownClass(cls):
        cls.conn.close()

    def test_roundtrip_conflict_and_audit(self):
        with self.conn:
            before = get_record(self.conn, "observation", 42)
            parent = get_record(self.conn, "cyclone", 7)
        updated = update_record(self.conn, "observation", 42, record_version(before),
                                {"lon": 190, "lat": 41, "slp": None})
        self.assertTrue(updated["changed"])
        self.assertEqual(updated["record"]["lon"], -170)
        self.assertEqual(updated["record"]["lat"], 41)
        self.assertIsNone(updated["record"]["slp"])
        for field in ("cic_id","datetime","cic_stage_type_id","velocity","direction_rumb",
                      "wind_max","wind_radius_50_1","wind_radius_30_1",
                      "wind_radius_50_2","wind_radius_30_2","info","dti"):
            self.assertEqual(updated["record"][field], before[field], field)
        with self.assertRaises(EditConflict):
            update_record(self.conn, "observation", 42, record_version(before), {"slp": 985})
        with self.conn:
            after = get_record(self.conn, "observation", 42)
            parent_after = get_record(self.conn, "cyclone", 7)
            self.assertIsNone(after["slp"])
            self.assertNotEqual(parent["dtu"], parent_after["dtu"])
            with self.conn.cursor() as c:
                c.execute("SELECT ST_SRID(coord::geometry), ST_GeometryType(coord::geometry) FROM ciclones.cic_property WHERE id=42")
                self.assertEqual(c.fetchone(), (4326, "ST_Point"))
                c.execute("SELECT table_name, record_id, old_record->>'slp', new_record->>'slp' FROM ciclones.desktop_edit_audit")
                self.assertEqual(c.fetchall(), [("cic_property",42,"980",None)])
        with self.assertRaises(ValueError):
            update_record(self.conn, "cyclone", 7, record_version(parent_after), {"datasource_id":25})
        with self.assertRaises(ValueError):
            update_record(self.conn, "cyclone", 7, record_version(parent_after), {"cic_type_id":16})
        changed = update_record(self.conn, "cyclone", 7, record_version(parent_after), {"name":"O'Brien"})
        self.assertEqual(changed["record"]["name"], "O'Brien")
        for field in ("id","cic_type_id","cic_sub_type_id","datasource_id","info","dti"):
            self.assertEqual(changed["record"][field], parent_after[field], field)
        with self.conn:
            with self.conn.cursor() as c:
                c.execute("SELECT table_name, record_id FROM ciclones.desktop_edit_audit ORDER BY audit_id")
                self.assertEqual(c.fetchall(), [("cic_property",42),("cic",7)])
