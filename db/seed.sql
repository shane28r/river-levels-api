-- Hand-written test data for the integration tests. Loaded after db/schema.sql.
--
-- The stations are invented; measure ids follow the Environment Agency's notation.
-- Ids are explicit and timestamps are UTC (+00), so tests can rely on both.
--
-- Cases, with the docs/PORT_PLAN.md section 3 caveat each one covers:
--   Station 1 (T1001)    complete station: range, location, level measure 101, flow measure 102
--   Station 2 (T1002)    typical range stored as the -1 sentinel          (sentinels)
--   Station 3 (T1003)    latitude and longitude stored as 0.0 sentinels   (sentinels)
--   Stations 4, 5 (T1004) two stations share one reference; lowest id wins (no unique reference)
--   Station 6 (T1006)    no measures at all                               (left join in the list)
--   Stations 7-10        station search cases (docs/features/station-search/design.md):
--     T1007 Ross-on-Wye       hyphenated label and town on the River Wye; "wye ross"
--     T1008 St Mary's Bridge  apostrophe; rain gauge with no town or river
--     T1009 Wyebridge         label starts with "wye"; ranks above Ross-on-Wye for "wye"
--     T1010 Kingston          "upon" matches its town, Kingston upon Thames; "ton" matches nothing
--   Readings 1001-1003   three level readings on 1 Dec, the last at 23:45; daily max 0.90
--   Reading 1004         00:15 on 2 Dec, just after UTC midnight; belongs to 2 Dec
--   Reading 1005         exact duplicate of 1004                          (duplicate readings)
--   Reading 1006         flow on 1 Dec, larger than any level value       (daily max per measure)
--   Reading 1007         station_id says 2, but measure 101 is station 1's; the ids disagree,
--                        so it counts for neither station           (join through the type)
--   Reading 1008         reading on the sentinel-range station 2
--   Reading 1009         no timestamp, on measure 101                     (nullable columns)
--   Reading 1010         no reading type, on station 1                    (nullable columns)
--
-- Expected daily maxima for measure 101: 0.90 on 1 Dec and 0.40 on 2 Dec, nothing on 3 Dec
-- (reading 1007 is left out). Station 2 has only reading 1008's 1.10 on 1 Dec.
-- Readings 1009 and 1010 are larger than any other level value, so a query that doesn't
-- skip them gets the wrong answer.
--
-- The sequences are moved past the explicit ids at the end, so a later test that inserts
-- with nextval() doesn't collide with seeded rows.

INSERT INTO public.station (
    id, station_reference, label, town, river_name, ea_area_name, ea_region_name,
    lat, lon, typical_range_low, typical_range_high
) VALUES
    (1, 'T1001', 'Millbrook Weir', 'Millbrook', 'River Test', 'Thames', 'South East',
     51.50, -0.12, 0.20, 1.50),
    -- Sentinels: -1 means "no typical range".
    (2, 'T1002', 'Ashford Bridge', 'Ashford', 'River Ash', 'Thames', 'South East',
     51.43, -0.46, -1, -1),
    -- Sentinels: 0.0 latitude and longitude mean "no location".
    (3, 'T1003', 'Hollow Lane', 'Hollowford', 'River Holl', 'Wessex', 'South West',
     0.0, 0.0, 0.10, 0.90),
    -- No unique reference: 4 and 5 share T1004. A lookup by reference must pick id 4.
    (4, 'T1004', 'Kingsmead (first)', 'Kingsmead', 'River King', 'Anglian', 'East',
     52.20, 0.12, 0.30, 2.00),
    (5, 'T1004', 'Kingsmead (second)', 'Kingsmead', 'River King', 'Anglian', 'East',
     52.21, 0.13, 0.30, 2.00),
    -- Left join: this station has no measures, but must still be listed.
    (6, 'T1006', 'Quiet Pool', 'Stillwater', 'River Still', 'Midlands', 'Central',
     52.48, -1.90, 0.05, 0.75),
    -- Station search: punctuation in names, shared words across label, town and river.
    (7, 'T1007', 'Ross-on-Wye', 'Ross-on-Wye', 'River Wye', 'West Midlands', 'Midlands',
     51.91, -2.59, 0.40, 3.10),
    -- A rain gauge: no town, no river, and no typical range (-1 sentinels).
    (8, 'T1008', 'St Mary''s Bridge', NULL, NULL, 'Thames', 'South East',
     51.75, -1.26, -1, -1),
    (9, 'T1009', 'Wyebridge', 'Hay', 'River Wye', 'West Midlands', 'Midlands',
     52.07, -3.13, 0.25, 2.40),
    (10, 'T1010', 'Kingston', 'Kingston upon Thames', 'River Thames', 'Thames', 'South East',
     51.41, -0.31, 0.50, 4.20);

INSERT INTO public.station_reading_type (
    id, station_id, measure, parameter, qualifier, datum_type, period, unit_name, value_type
) VALUES
    (101, 1, 'T1001-level-stage-i-15_min-mASD', 'level', 'Stage', 'mASD', 900, 'mASD',
     'instantaneous'),
    (102, 1, 'T1001-flow--i-15_min-m3_s', 'flow', NULL, NULL, 900, 'm3/s', 'instantaneous'),
    (201, 2, 'T1002-level-stage-i-15_min-mASD', 'level', 'Stage', 'mASD', 900, 'mASD',
     'instantaneous'),
    (301, 3, 'T1003-level-stage-i-15_min-mASD', 'level', 'Stage', 'mASD', 900, 'mASD',
     'instantaneous'),
    (401, 4, 'T1004-level-stage-i-15_min-mASD', 'level', 'Stage', 'mASD', 900, 'mASD',
     'instantaneous'),
    (501, 5, 'T1004-level-stage-i-15_min-mASD-b', 'level', 'Stage', 'mASD', 900, 'mASD',
     'instantaneous'),
    (701, 7, 'T1007-level-stage-i-15_min-mASD', 'level', 'Stage', 'mASD', 900, 'mASD',
     'instantaneous'),
    (801, 8, 'T1008-rainfall-tipping_bucket_raingauge-t-15_min-mm', 'rainfall',
     'Tipping Bucket Raingauge', NULL, 900, 'mm', 'total'),
    (901, 9, 'T1009-level-stage-i-15_min-mASD', 'level', 'Stage', 'mASD', 900, 'mASD',
     'instantaneous'),
    (1001, 10, 'T1010-level-stage-i-15_min-mASD', 'level', 'Stage', 'mASD', 900, 'mASD',
     'instantaneous');

INSERT INTO public.station_reading (
    id, station_id, station_reading_type_id, time_stamp, station_reading
) VALUES
    -- Several readings for one measure on one UTC day.
    (1001, 1, 101, '2026-12-01 06:00:00+00', 0.50),
    (1002, 1, 101, '2026-12-01 18:00:00+00', 0.80),
    -- Either side of UTC midnight: 1003 is 1 Dec (the day's max), 1004 is 2 Dec.
    (1003, 1, 101, '2026-12-01 23:45:00+00', 0.90),
    (1004, 1, 101, '2026-12-02 00:15:00+00', 0.40),
    -- Duplicate readings: an exact copy of 1004.
    (1005, 1, 101, '2026-12-02 00:15:00+00', 0.40),
    -- Daily max per measure: flow on the same day must not become the level maximum.
    (1006, 1, 102, '2026-12-01 12:00:00+00', 12.50),
    -- Join through the type: station_id says 2, but measure 101 belongs to station 1.
    -- The two station ids disagree, so the reading counts for neither station.
    (1007, 2, 101, '2026-12-03 09:00:00+00', 0.60),
    (1008, 2, 201, '2026-12-01 12:00:00+00', 1.10),
    -- Nullable columns: a reading with no timestamp, and one with no reading type.
    (1009, 1, 101, NULL, 5.00),
    (1010, 1, NULL, '2026-12-01 12:00:00+00', 6.00);

SELECT setval('public.station_seq', 100);
SELECT setval('public.station_reading_type_seq', 2000);
SELECT setval('public.station_reading_seq', 2000);
