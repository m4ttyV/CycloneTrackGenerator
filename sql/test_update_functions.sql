-- Definitions supplied by the database owner/user.
-- Install ONLY in the isolated test database; production already has these functions.
-- SECURITY INVOKER (the PostgreSQL default) is intentionally preserved.
CREATE OR REPLACE FUNCTION ciclones.cic_property_update(
    _id integer, _cic_id integer, _cic_stage_type_id integer,
    _datetime timestamp without time zone, _location_wkt text,
    _slp double precision, _velocity double precision,
    _direction_rumb character varying, _wind_max double precision,
    _wind_radius_501 double precision, _wind_radius_301 double precision,
    _wind_radius_502 double precision, _wind_radius_302 double precision, _info text)
RETURNS void
LANGUAGE plpgsql
AS $function$
BEGIN
    UPDATE ciclones.cic_property
    SET id=_id, cic_id=_cic_id, cic_stage_type_id=_cic_stage_type_id,
        datetime=_datetime,
        coord=st_setsrid(st_geomfromtext(_location_wkt),4326),
        slp=_slp, velocity=_velocity, direction_rumb=_direction_rumb,
        wind_max=_wind_max, wind_radius_50_1=_wind_radius_501,
        wind_radius_30_1=_wind_radius_301, wind_radius_50_2=_wind_radius_502,
        wind_radius_30_2=_wind_radius_302, info=_info
    WHERE id = _id;
END;
$function$;

CREATE OR REPLACE FUNCTION ciclones.cic_update(
    _id integer, _cic_type_id integer, _name text, _info text,
    _cic_sub_type_id integer, _datasource_id integer)
RETURNS void
LANGUAGE plpgsql
AS $function$
BEGIN
    UPDATE ciclones.cic
    SET id=_id, cic_type_id=_cic_type_id, name=_name, info=_info,
        cic_sub_type_id=_cic_sub_type_id, datasource_id=_datasource_id,
        dtu=now()
    WHERE id = _id;
END;
$function$;
