import unittest
from unittest.mock import MagicMock, patch
from engine.editing import validate_changes, update_record, record_version, EditConflict
import desktop_bridge as bridge


class EditingTests(unittest.TestCase):
    def test_validation(self):
        self.assertEqual(validate_changes("observation", {"lon": 190, "slp": None}),
                         {"lon": -170.0, "slp": None})
        for changes in ({"id": 1}, {"cic_id": 2}, {"slp": True}, {"lat": 91},
                        {"lon": 361}, {"wind_max": -1}, {"slp": float("nan")},
                        {"datetime": "2026-01-01T00:00:00+00:00"}):
            with self.assertRaises(ValueError):
                validate_changes("observation", changes)
        with self.assertRaises(ValueError):
            validate_changes("cyclone", {"cic_type_id": 16})

    def test_update_coordinates_and_nullable_value(self):
        conn = MagicMock()
        cur = conn.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value = (42,)
        before = {"id": 42, "cic_id": 7, "lat": 40.0, "lon": 140.0, "slp": 980.0,
                  "cic_stage_type_id": None, "datetime": "2026-01-01T00:00:00",
                  "velocity": 21.5, "direction_rumb": "NE", "wind_max": 33.0,
                  "wind_radius_50_1": 101.0, "wind_radius_30_1": 202.0,
                  "wind_radius_50_2": 303.0, "wind_radius_30_2": 404.0, "info": None}
        after = dict(before, lon=-170.0, slp=None)
        with patch("engine.editing.get_record", side_effect=[before, after]) as read:
            result = update_record(conn, "observation", 42, record_version(before),
                                   {"lon": 190, "slp": None})
        read.assert_any_call(conn, "observation", 42, lock=True)
        sql, args = cur.execute.call_args.args
        self.assertIn("SELECT ciclones.cic_property_update(", sql)
        self.assertNotIn("UPDATE ciclones.cic_property", sql)
        self.assertEqual(args, (42, 7, None, "2026-01-01T00:00:00",
                                "POINT(-170.0 40.0)", None, 21.5, "NE", 33.0,
                                101.0, 202.0, 303.0, 404.0, None))
        self.assertTrue(result["changed"])
        self.assertEqual(result["record"], after)
        conn.__exit__.assert_called_once_with(None, None, None)

    def test_conflict_does_not_write(self):
        conn = MagicMock()
        with patch("engine.editing.get_record", return_value={"id":42,"slp":975}):
            with self.assertRaises(EditConflict):
                update_record(conn, "observation", 42, record_version({"id":42,"slp":980}),
                              {"slp":985})
        conn.cursor.assert_not_called()
        self.assertIs(conn.__exit__.call_args.args[0], EditConflict)

    def test_invalid_dictionary_rolls_back(self):
        conn = MagicMock()
        cur = conn.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value = None
        before = {"id": 42, "cic_type_id": 3, "datasource_id": 22}
        with patch("engine.editing.get_record", return_value=before):
            with self.assertRaises(ValueError):
                update_record(conn, "cyclone", 42, record_version(before), {"datasource_id": 5})
        self.assertEqual(cur.execute.call_count, 1)
        self.assertIn("dic_part = %s", cur.execute.call_args.args[0])
        self.assertIs(conn.__exit__.call_args.args[0], ValueError)

    def test_cyclone_update_timestamp_and_parameterization(self):
        conn = MagicMock()
        cur = conn.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value = (42,)
        before = {"id":42,"name":"old","dtu":"2026-01-01T00:00:00",
                  "cic_type_id":3,"cic_sub_type_id":25,"datasource_id":22,"info":None}
        after = dict(before, name="O'Brien")
        with patch("engine.editing.get_record", side_effect=[before, after]):
            update_record(conn, "cyclone", 42, record_version(before), {"name":"O'Brien"})
        sql, args = cur.execute.call_args.args
        self.assertIn("SELECT ciclones.cic_update(", sql)
        self.assertNotIn("O'Brien", sql)
        self.assertEqual(args, (42,3,"O'Brien",None,25,22))

    def test_void_function_silent_failure_rolls_back(self):
        conn = MagicMock()
        before = {"id":42,"name":"old","cic_type_id":3,"cic_sub_type_id":25,
                  "datasource_id":22,"info":None}
        with patch("engine.editing.get_record", side_effect=[before, before]):
            with self.assertRaises(EditConflict):
                update_record(conn, "cyclone", 42, record_version(before), {"name":"new"})
        self.assertIs(conn.__exit__.call_args.args[0], EditConflict)

    def test_id_16_cannot_be_selected(self):
        conn = MagicMock()
        with self.assertRaises(ValueError):
            update_record(conn, "cyclone", 42, "0"*64, {"cic_type_id":16})
        conn.cursor.assert_not_called()

    def test_unchanged_legacy_type_is_retained(self):
        conn = MagicMock()
        before = {"id":42,"name":"old","cic_type_id":16,"cic_sub_type_id":25,
                  "datasource_id":22,"info":None}
        with patch("engine.editing.get_record", side_effect=[before, dict(before, name="new")]):
            update_record(conn, "cyclone", 42, record_version(before), {"name":"new"})
        args = conn.cursor.return_value.__enter__.return_value.execute.call_args.args[1]
        self.assertEqual(args, (42,16,"new",None,25,22))

    def test_noop_and_confirmation(self):
        conn = MagicMock()
        before = {"id":42,"slp":980.0}
        with patch("engine.editing.get_record", return_value=before):
            self.assertFalse(update_record(conn, "observation", 42, record_version(before),
                                           {"slp":980})["changed"])
        conn.cursor.assert_not_called()
        with patch.object(bridge, "_connect") as connect:
            with self.assertRaises(ValueError):
                bridge.dispatch({"action":"update-observation","id":42})
            connect.assert_not_called()
