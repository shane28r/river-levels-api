-- Schema of the Java ingestor's river_levels database. Do not edit by hand: re-dump instead.
--
-- Source:  the live river_levels database the Java ingestor writes (Hibernate ddl-auto: update)
-- Dumped:  2026-12-17, PostgreSQL 18.6
-- Command: docker exec postgres-db-1 pg_dump --schema-only --no-owner --no-privileges \
--              -U postgres -d river_levels > db/schema.sql
--
-- To refresh, re-run the command, put this header back and review the diff. The \restrict
-- key below changes on every dump. Tests load this file with tests/integration/sql_files.py,
-- which skips psql meta-commands such as \restrict.

--
-- PostgreSQL database dump
--

\restrict I9E642B4CIKBSJgKHECFvKZf3uyKUEuh0wFDbHefEkU19KmnzoSEpfXIhF2UOuP

-- Dumped from database version 18.6 (Debian 18.6-1.pgdg13+2)
-- Dumped by pg_dump version 18.6 (Debian 18.6-1.pgdg13+2)

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET transaction_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: processed_file; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.processed_file (
    id bigint NOT NULL,
    file_name character varying(255)
);


--
-- Name: processed_file_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.processed_file_seq
    START WITH 1
    INCREMENT BY 50
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: station; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.station (
    id bigint NOT NULL,
    ea_area_name character varying(255),
    ea_region_name character varying(255),
    label character varying(255),
    lat double precision NOT NULL,
    lon double precision NOT NULL,
    river_name character varying(255),
    station_reference character varying(255),
    town character varying(255),
    typical_range_high double precision NOT NULL,
    typical_range_low double precision NOT NULL
);


--
-- Name: station_reading; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.station_reading (
    id bigint NOT NULL,
    station_reading double precision NOT NULL,
    time_stamp timestamp(6) with time zone,
    station_id bigint,
    station_reading_type_id bigint
);


--
-- Name: station_reading_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.station_reading_seq
    START WITH 1
    INCREMENT BY 50
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: station_reading_type; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.station_reading_type (
    id bigint NOT NULL,
    datum_type character varying(255),
    measure character varying(255),
    parameter character varying(255),
    period bigint NOT NULL,
    qualifier character varying(255),
    station_id bigint NOT NULL,
    unit_name character varying(255),
    value_type character varying(255)
);


--
-- Name: station_reading_type_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.station_reading_type_seq
    START WITH 1
    INCREMENT BY 50
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: station_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.station_seq
    START WITH 1
    INCREMENT BY 50
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: processed_file processed_file_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.processed_file
    ADD CONSTRAINT processed_file_pkey PRIMARY KEY (id);


--
-- Name: station station_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.station
    ADD CONSTRAINT station_pkey PRIMARY KEY (id);


--
-- Name: station_reading station_reading_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.station_reading
    ADD CONSTRAINT station_reading_pkey PRIMARY KEY (id);


--
-- Name: station_reading_type station_reading_type_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.station_reading_type
    ADD CONSTRAINT station_reading_type_pkey PRIMARY KEY (id);


--
-- Name: station_reading_station_id_index; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX station_reading_station_id_index ON public.station_reading USING btree (station_id);


--
-- Name: station_reading fk61u6baq0qu7iwn5md6mfthl5q; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.station_reading
    ADD CONSTRAINT fk61u6baq0qu7iwn5md6mfthl5q FOREIGN KEY (station_id) REFERENCES public.station(id);


--
-- Name: station_reading fki6g9rv6xcjpduv5m41re1uo4p; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.station_reading
    ADD CONSTRAINT fki6g9rv6xcjpduv5m41re1uo4p FOREIGN KEY (station_reading_type_id) REFERENCES public.station_reading_type(id);


--
-- PostgreSQL database dump complete
--

\unrestrict I9E642B4CIKBSJgKHECFvKZf3uyKUEuh0wFDbHefEkU19KmnzoSEpfXIhF2UOuP

