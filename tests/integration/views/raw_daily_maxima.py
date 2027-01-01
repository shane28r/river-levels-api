"""The daily maxima worked out from every reading: the slow query that `daily_maximum` replaces.

Kept as the definition of the right answer, so the tests can check the table against it.
"""

RAW_DAILY_MAX_SQL = """
SELECT (r.time_stamp AT TIME ZONE 'UTC')::date AS day,
       t.measure                               AS measure_id,
       max(r.station_reading)                  AS max_value
FROM public.station_reading AS r
JOIN public.station_reading_type AS t ON t.id = r.station_reading_type_id
WHERE r.station_id = :station_id
  AND t.station_id = :station_id
  AND t.measure IN :measure_ids
  AND r.time_stamp >= :from_ts
  AND r.time_stamp <  :to_ts
  AND r.station_reading NOT IN ('NaN'::float8, 'Infinity'::float8, '-Infinity'::float8)
GROUP BY (r.time_stamp AT TIME ZONE 'UTC')::date, t.measure
ORDER BY day, t.measure COLLATE "C"
"""
