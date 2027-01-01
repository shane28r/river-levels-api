-- The highest reading of each measure on each UTC day, kept in a small table so that the API
-- doesn't have to work it out from every reading (docs/adr/0008-daily-maximums-table.md).
--
-- The API only reads daily_maximum. Whatever loads the readings fills it, by running this file
-- and then:
--
--     CALL public.refresh_daily_maximums();
--     VACUUM (ANALYZE) public.daily_maximum;
--
-- Both are safe to run again, and the first run fills the table from every reading there is.
-- Run them as the login that owns the other tables, and not while readings are being loaded.
--
-- river-levels-infra has a copy, terraform/server/daily-maximums.sql, which the server runs.
-- Change both together.

-- The key's index also holds the value, so a graph is read from the index alone.
CREATE TABLE IF NOT EXISTS public.daily_maximum (
    station_reading_type_id bigint NOT NULL,
    day date NOT NULL,
    max_value double precision NOT NULL,
    PRIMARY KEY (station_reading_type_id, day) INCLUDE (max_value)
);

-- One row: the last reading dealt with. New readings always get higher ids, including those of
-- an older day loaded later, so everything after this id is still to do.
CREATE TABLE IF NOT EXISTS public.daily_maximum_progress (
    only_row boolean PRIMARY KEY DEFAULT true CHECK (only_row),
    last_reading_id bigint NOT NULL
);
INSERT INTO public.daily_maximum_progress (last_reading_id) VALUES (0) ON CONFLICT DO NOTHING;

-- Deals with the next batch of readings, and returns false when there are none left. The rows and
-- the progress are saved together, so a run that is stopped carries on where it got to.
CREATE OR REPLACE FUNCTION public.add_next_daily_maximums(batch_size bigint DEFAULT 5000000)
RETURNS boolean LANGUAGE plpgsql AS $$
DECLARE
    first_id bigint;
    last_id bigint;
    newest_id bigint;
BEGIN
    SELECT last_reading_id INTO STRICT first_id FROM public.daily_maximum_progress FOR UPDATE;
    SELECT max(id) INTO newest_id FROM public.station_reading;
    IF newest_id IS NULL OR newest_id <= first_id THEN
        RETURN false;
    END IF;
    last_id := least(first_id + batch_size, newest_id);

    -- A reading counts only when its own station and its measure's station agree.
    INSERT INTO public.daily_maximum AS d (station_reading_type_id, day, max_value)
    SELECT t.id, (r.time_stamp AT TIME ZONE 'UTC')::date, max(r.station_reading)
    FROM public.station_reading AS r
    JOIN public.station_reading_type AS t
      ON t.id = r.station_reading_type_id AND t.station_id = r.station_id
    WHERE r.id > first_id AND r.id <= last_id
      AND r.time_stamp IS NOT NULL
      AND r.station_reading NOT IN ('NaN'::float8, 'Infinity'::float8, '-Infinity'::float8)
    GROUP BY 1, 2
    ON CONFLICT (station_reading_type_id, day) DO UPDATE
        SET max_value = EXCLUDED.max_value
        WHERE EXCLUDED.max_value > d.max_value;

    UPDATE public.daily_maximum_progress SET last_reading_id = last_id;
    RAISE NOTICE 'Daily maximums: done up to reading % of %', last_id, newest_id;
    RETURN true;
END
$$;

-- Brings the table up to date, saving after each batch. Call it outside a transaction.
CREATE OR REPLACE PROCEDURE public.refresh_daily_maximums(batch_size bigint DEFAULT 5000000)
LANGUAGE plpgsql AS $$
BEGIN
    WHILE public.add_next_daily_maximums(batch_size) LOOP
        COMMIT;
    END LOOP;
END
$$;
