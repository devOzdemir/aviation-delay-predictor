--
-- PostgreSQL database dump
--

\restrict E3txPur9emuPn6bHhFBChV1NMgxFmMWGrpdYjq37RUCccKd3RgeS0JaDlkzOCUz

-- Dumped from database version 16.9
-- Dumped by pg_dump version 18.4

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
-- Name: alembic_version; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.alembic_version (
    version_num character varying(32) NOT NULL
);


--
-- Name: bronze_flight_scrapes; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.bronze_flight_scrapes (
    id bigint NOT NULL,
    scraped_at timestamp with time zone NOT NULL,
    scrape_airport_iata character varying(5) NOT NULL,
    direction character varying(11) NOT NULL,
    route_type character varying(13) NOT NULL,
    flight_number character varying(10) NOT NULL,
    flight_date_raw character varying(12),
    status_raw character varying(60),
    airline_name character varying(80),
    location_display character varying(80),
    scheduled_time_str character varying(6),
    estimated_time_str character varying(6),
    baggage_belt text,
    CONSTRAINT bronze_flight_scrapes_direction_check CHECK (((direction)::text = ANY ((ARRAY['arrival'::character varying, 'departure'::character varying])::text[]))),
    CONSTRAINT bronze_flight_scrapes_route_type_check CHECK (((route_type)::text = ANY ((ARRAY['domestic'::character varying, 'international'::character varying])::text[])))
);


--
-- Name: bronze_flight_scrapes_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.bronze_flight_scrapes_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: bronze_flight_scrapes_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.bronze_flight_scrapes_id_seq OWNED BY public.bronze_flight_scrapes.id;


--
-- Name: datasets; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.datasets (
    dataset_uuid character varying(36) NOT NULL,
    experiment_id integer NOT NULL,
    name character varying(500) NOT NULL,
    digest character varying(36) NOT NULL,
    dataset_source_type character varying(36) NOT NULL,
    dataset_source text NOT NULL,
    dataset_schema text,
    dataset_profile text
);


--
-- Name: experiment_tags; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.experiment_tags (
    key character varying(250) NOT NULL,
    value character varying(5000),
    experiment_id integer NOT NULL
);


--
-- Name: experiments; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.experiments (
    experiment_id integer NOT NULL,
    name character varying(256) NOT NULL,
    artifact_location character varying(256),
    lifecycle_stage character varying(32),
    creation_time bigint,
    last_update_time bigint,
    CONSTRAINT experiments_lifecycle_stage CHECK (((lifecycle_stage)::text = ANY ((ARRAY['active'::character varying, 'deleted'::character varying])::text[])))
);


--
-- Name: experiments_experiment_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.experiments_experiment_id_seq
    AS integer
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: experiments_experiment_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.experiments_experiment_id_seq OWNED BY public.experiments.experiment_id;


--
-- Name: gold_features; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.gold_features (
    id bigint NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    silver_flight_id bigint NOT NULL,
    pipeline_run_id character varying(80),
    feature_version character varying(10) NOT NULL,
    departure_hour smallint NOT NULL,
    departure_day_of_week smallint NOT NULL,
    departure_month smallint NOT NULL,
    departure_season smallint NOT NULL,
    is_weekend boolean NOT NULL,
    is_night_flight boolean NOT NULL,
    origin_iata character varying(5) NOT NULL,
    destination_iata character varying(5) NOT NULL,
    airline_name character varying(120),
    route_key character varying(12) NOT NULL,
    direction character varying(11) NOT NULL,
    route_type character varying(13) NOT NULL,
    origin_temperature_c numeric,
    origin_wind_speed_kmh numeric,
    origin_wind_direction smallint,
    origin_precipitation_mm numeric,
    origin_cloud_cover_pct smallint,
    origin_visibility_m integer,
    origin_weather_category character varying(15) NOT NULL,
    dest_temperature_c numeric,
    dest_wind_speed_kmh numeric,
    dest_wind_direction smallint,
    dest_precipitation_mm numeric,
    dest_cloud_cover_pct smallint,
    dest_visibility_m integer,
    dest_weather_category character varying(15) NOT NULL,
    is_delayed boolean NOT NULL,
    departure_delay_min integer NOT NULL,
    CONSTRAINT gold_features_direction_check CHECK (((direction)::text = ANY ((ARRAY['arrival'::character varying, 'departure'::character varying])::text[]))),
    CONSTRAINT gold_features_route_type_check CHECK (((route_type)::text = ANY ((ARRAY['domestic'::character varying, 'international'::character varying])::text[])))
);


--
-- Name: gold_features_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.gold_features_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: gold_features_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.gold_features_id_seq OWNED BY public.gold_features.id;


--
-- Name: input_tags; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.input_tags (
    input_uuid character varying(36) NOT NULL,
    name character varying(255) NOT NULL,
    value character varying(500) NOT NULL
);


--
-- Name: inputs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.inputs (
    input_uuid character varying(36) NOT NULL,
    source_type character varying(36) NOT NULL,
    source_id character varying(36) NOT NULL,
    destination_type character varying(36) NOT NULL,
    destination_id character varying(36) NOT NULL
);


--
-- Name: latest_metrics; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.latest_metrics (
    key character varying(250) NOT NULL,
    value double precision NOT NULL,
    "timestamp" bigint,
    step bigint NOT NULL,
    is_nan boolean NOT NULL,
    run_uuid character varying(32) NOT NULL
);


--
-- Name: metrics; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.metrics (
    key character varying(250) NOT NULL,
    value double precision NOT NULL,
    "timestamp" bigint NOT NULL,
    run_uuid character varying(32) NOT NULL,
    step bigint DEFAULT '0'::bigint NOT NULL,
    is_nan boolean DEFAULT false NOT NULL
);


--
-- Name: model_predictions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.model_predictions (
    id bigint NOT NULL,
    predicted_at timestamp with time zone DEFAULT now() NOT NULL,
    track character varying(10) NOT NULL,
    flight_number character varying(10),
    scheduled_departure timestamp with time zone,
    model_name character varying(60) NOT NULL,
    model_version character varying(10) NOT NULL,
    mlflow_run_id character varying(50),
    delay_probability numeric(5,4),
    predicted_delay_min integer,
    input_features jsonb NOT NULL,
    actual_is_delayed boolean,
    actual_delay_min integer,
    feedback_recorded_at timestamp with time zone,
    CONSTRAINT model_predictions_track_check CHECK (((track)::text = ANY ((ARRAY['poc'::character varying, 'live'::character varying])::text[])))
);


--
-- Name: model_predictions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.model_predictions_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: model_predictions_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.model_predictions_id_seq OWNED BY public.model_predictions.id;


--
-- Name: model_version_tags; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.model_version_tags (
    key character varying(250) NOT NULL,
    value character varying(5000),
    name character varying(256) NOT NULL,
    version integer NOT NULL
);


--
-- Name: model_versions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.model_versions (
    name character varying(256) NOT NULL,
    version integer NOT NULL,
    creation_time bigint,
    last_updated_time bigint,
    description character varying(5000),
    user_id character varying(256),
    current_stage character varying(20),
    source character varying(500),
    run_id character varying(32),
    status character varying(20),
    status_message character varying(500),
    run_link character varying(500),
    storage_location character varying(500)
);


--
-- Name: params; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.params (
    key character varying(250) NOT NULL,
    value character varying(8000) NOT NULL,
    run_uuid character varying(32) NOT NULL
);


--
-- Name: registered_model_aliases; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.registered_model_aliases (
    alias character varying(256) NOT NULL,
    version integer NOT NULL,
    name character varying(256) NOT NULL
);


--
-- Name: registered_model_tags; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.registered_model_tags (
    key character varying(250) NOT NULL,
    value character varying(5000),
    name character varying(256) NOT NULL
);


--
-- Name: registered_models; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.registered_models (
    name character varying(256) NOT NULL,
    creation_time bigint,
    last_updated_time bigint,
    description character varying(5000)
);


--
-- Name: runs; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.runs (
    run_uuid character varying(32) NOT NULL,
    name character varying(250),
    source_type character varying(20),
    source_name character varying(500),
    entry_point_name character varying(50),
    user_id character varying(256),
    status character varying(9),
    start_time bigint,
    end_time bigint,
    source_version character varying(50),
    lifecycle_stage character varying(20),
    artifact_uri character varying(200),
    experiment_id integer,
    deleted_time bigint,
    CONSTRAINT runs_lifecycle_stage CHECK (((lifecycle_stage)::text = ANY ((ARRAY['active'::character varying, 'deleted'::character varying])::text[]))),
    CONSTRAINT runs_status_check CHECK (((status)::text = ANY ((ARRAY['SCHEDULED'::character varying, 'FAILED'::character varying, 'FINISHED'::character varying, 'RUNNING'::character varying, 'KILLED'::character varying])::text[]))),
    CONSTRAINT source_type CHECK (((source_type)::text = ANY ((ARRAY['NOTEBOOK'::character varying, 'JOB'::character varying, 'LOCAL'::character varying, 'UNKNOWN'::character varying, 'PROJECT'::character varying])::text[])))
);


--
-- Name: silver_flights; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.silver_flights (
    id bigint NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    flight_number character varying(15) NOT NULL,
    flight_date date NOT NULL,
    direction character varying(11) NOT NULL,
    scrape_airport_iata character varying(5) NOT NULL,
    airline_name character varying(120),
    origin_iata character varying(5),
    destination_iata character varying(5),
    status character varying(12) NOT NULL,
    scheduled_departure timestamp with time zone NOT NULL,
    estimated_departure timestamp with time zone,
    departure_delay_min integer,
    is_landed boolean DEFAULT false NOT NULL,
    origin_temperature_c numeric,
    origin_wind_speed_kmh numeric,
    origin_wind_direction smallint,
    origin_precipitation_mm numeric,
    origin_cloud_cover_pct smallint,
    origin_visibility_m integer,
    origin_weather_code smallint,
    origin_weather_fetched boolean DEFAULT false NOT NULL,
    dest_temperature_c numeric,
    dest_wind_speed_kmh numeric,
    dest_wind_direction smallint,
    dest_precipitation_mm numeric,
    dest_cloud_cover_pct smallint,
    dest_visibility_m integer,
    dest_weather_code smallint,
    dest_weather_fetched boolean DEFAULT false NOT NULL,
    bronze_scrape_count integer DEFAULT 1 NOT NULL,
    first_seen_at timestamp with time zone DEFAULT now() NOT NULL,
    last_scraped_at timestamp with time zone NOT NULL,
    CONSTRAINT silver_flights_direction_check CHECK (((direction)::text = ANY ((ARRAY['arrival'::character varying, 'departure'::character varying])::text[]))),
    CONSTRAINT silver_flights_status_check CHECK (((status)::text = ANY ((ARRAY['scheduled'::character varying, 'delayed'::character varying, 'departed'::character varying, 'landed'::character varying, 'cancelled'::character varying])::text[])))
);


--
-- Name: silver_flights_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

CREATE SEQUENCE public.silver_flights_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1;


--
-- Name: silver_flights_id_seq; Type: SEQUENCE OWNED BY; Schema: public; Owner: -
--

ALTER SEQUENCE public.silver_flights_id_seq OWNED BY public.silver_flights.id;


--
-- Name: tags; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.tags (
    key character varying(250) NOT NULL,
    value character varying(8000),
    run_uuid character varying(32) NOT NULL
);


--
-- Name: trace_info; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.trace_info (
    request_id character varying(50) NOT NULL,
    experiment_id integer NOT NULL,
    timestamp_ms bigint NOT NULL,
    execution_time_ms bigint,
    status character varying(50) NOT NULL
);


--
-- Name: trace_request_metadata; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.trace_request_metadata (
    key character varying(250) NOT NULL,
    value character varying(8000),
    request_id character varying(50) NOT NULL
);


--
-- Name: trace_tags; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.trace_tags (
    key character varying(250) NOT NULL,
    value character varying(8000),
    request_id character varying(50) NOT NULL
);


--
-- Name: bronze_flight_scrapes id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bronze_flight_scrapes ALTER COLUMN id SET DEFAULT nextval('public.bronze_flight_scrapes_id_seq'::regclass);


--
-- Name: experiments experiment_id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.experiments ALTER COLUMN experiment_id SET DEFAULT nextval('public.experiments_experiment_id_seq'::regclass);


--
-- Name: gold_features id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.gold_features ALTER COLUMN id SET DEFAULT nextval('public.gold_features_id_seq'::regclass);


--
-- Name: model_predictions id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.model_predictions ALTER COLUMN id SET DEFAULT nextval('public.model_predictions_id_seq'::regclass);


--
-- Name: silver_flights id; Type: DEFAULT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.silver_flights ALTER COLUMN id SET DEFAULT nextval('public.silver_flights_id_seq'::regclass);


--
-- Name: alembic_version alembic_version_pkc; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.alembic_version
    ADD CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num);


--
-- Name: bronze_flight_scrapes bronze_flight_scrapes_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bronze_flight_scrapes
    ADD CONSTRAINT bronze_flight_scrapes_pkey PRIMARY KEY (id);


--
-- Name: datasets dataset_pk; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.datasets
    ADD CONSTRAINT dataset_pk PRIMARY KEY (experiment_id, name, digest);


--
-- Name: experiments experiment_pk; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.experiments
    ADD CONSTRAINT experiment_pk PRIMARY KEY (experiment_id);


--
-- Name: experiment_tags experiment_tag_pk; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.experiment_tags
    ADD CONSTRAINT experiment_tag_pk PRIMARY KEY (key, experiment_id);


--
-- Name: experiments experiments_name_key; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.experiments
    ADD CONSTRAINT experiments_name_key UNIQUE (name);


--
-- Name: gold_features gold_features_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.gold_features
    ADD CONSTRAINT gold_features_pkey PRIMARY KEY (id);


--
-- Name: input_tags input_tags_pk; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.input_tags
    ADD CONSTRAINT input_tags_pk PRIMARY KEY (input_uuid, name);


--
-- Name: inputs inputs_pk; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.inputs
    ADD CONSTRAINT inputs_pk PRIMARY KEY (source_type, source_id, destination_type, destination_id);


--
-- Name: latest_metrics latest_metric_pk; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.latest_metrics
    ADD CONSTRAINT latest_metric_pk PRIMARY KEY (key, run_uuid);


--
-- Name: metrics metric_pk; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.metrics
    ADD CONSTRAINT metric_pk PRIMARY KEY (key, "timestamp", step, run_uuid, value, is_nan);


--
-- Name: model_predictions model_predictions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.model_predictions
    ADD CONSTRAINT model_predictions_pkey PRIMARY KEY (id);


--
-- Name: model_versions model_version_pk; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.model_versions
    ADD CONSTRAINT model_version_pk PRIMARY KEY (name, version);


--
-- Name: model_version_tags model_version_tag_pk; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.model_version_tags
    ADD CONSTRAINT model_version_tag_pk PRIMARY KEY (key, name, version);


--
-- Name: params param_pk; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.params
    ADD CONSTRAINT param_pk PRIMARY KEY (key, run_uuid);


--
-- Name: registered_model_aliases registered_model_alias_pk; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.registered_model_aliases
    ADD CONSTRAINT registered_model_alias_pk PRIMARY KEY (name, alias);


--
-- Name: registered_models registered_model_pk; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.registered_models
    ADD CONSTRAINT registered_model_pk PRIMARY KEY (name);


--
-- Name: registered_model_tags registered_model_tag_pk; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.registered_model_tags
    ADD CONSTRAINT registered_model_tag_pk PRIMARY KEY (key, name);


--
-- Name: runs run_pk; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.runs
    ADD CONSTRAINT run_pk PRIMARY KEY (run_uuid);


--
-- Name: silver_flights silver_flights_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.silver_flights
    ADD CONSTRAINT silver_flights_pkey PRIMARY KEY (id);


--
-- Name: tags tag_pk; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tags
    ADD CONSTRAINT tag_pk PRIMARY KEY (key, run_uuid);


--
-- Name: trace_info trace_info_pk; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.trace_info
    ADD CONSTRAINT trace_info_pk PRIMARY KEY (request_id);


--
-- Name: trace_request_metadata trace_request_metadata_pk; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.trace_request_metadata
    ADD CONSTRAINT trace_request_metadata_pk PRIMARY KEY (key, request_id);


--
-- Name: trace_tags trace_tag_pk; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.trace_tags
    ADD CONSTRAINT trace_tag_pk PRIMARY KEY (key, request_id);


--
-- Name: bronze_flight_scrapes uq_bronze_flight_scrape; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.bronze_flight_scrapes
    ADD CONSTRAINT uq_bronze_flight_scrape UNIQUE (flight_number, flight_date_raw, scraped_at, scrape_airport_iata, direction);


--
-- Name: gold_features uq_gold_feature_version; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.gold_features
    ADD CONSTRAINT uq_gold_feature_version UNIQUE (silver_flight_id, feature_version);


--
-- Name: silver_flights uq_silver_flight; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.silver_flights
    ADD CONSTRAINT uq_silver_flight UNIQUE (flight_number, flight_date, direction, scrape_airport_iata);


--
-- Name: index_datasets_dataset_uuid; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX index_datasets_dataset_uuid ON public.datasets USING btree (dataset_uuid);


--
-- Name: index_datasets_experiment_id_dataset_source_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX index_datasets_experiment_id_dataset_source_type ON public.datasets USING btree (experiment_id, dataset_source_type);


--
-- Name: index_inputs_destination_type_destination_id_source_type; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX index_inputs_destination_type_destination_id_source_type ON public.inputs USING btree (destination_type, destination_id, source_type);


--
-- Name: index_inputs_input_uuid; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX index_inputs_input_uuid ON public.inputs USING btree (input_uuid);


--
-- Name: index_latest_metrics_run_uuid; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX index_latest_metrics_run_uuid ON public.latest_metrics USING btree (run_uuid);


--
-- Name: index_metrics_run_uuid; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX index_metrics_run_uuid ON public.metrics USING btree (run_uuid);


--
-- Name: index_params_run_uuid; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX index_params_run_uuid ON public.params USING btree (run_uuid);


--
-- Name: index_tags_run_uuid; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX index_tags_run_uuid ON public.tags USING btree (run_uuid);


--
-- Name: index_trace_info_experiment_id_timestamp_ms; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX index_trace_info_experiment_id_timestamp_ms ON public.trace_info USING btree (experiment_id, timestamp_ms);


--
-- Name: index_trace_request_metadata_request_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX index_trace_request_metadata_request_id ON public.trace_request_metadata USING btree (request_id);


--
-- Name: index_trace_tags_request_id; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX index_trace_tags_request_id ON public.trace_tags USING btree (request_id);


--
-- Name: ix_bronze_flight_lookup; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_bronze_flight_lookup ON public.bronze_flight_scrapes USING btree (flight_number, flight_date_raw);


--
-- Name: ix_bronze_scraped_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_bronze_scraped_at ON public.bronze_flight_scrapes USING btree (scraped_at DESC);


--
-- Name: ix_gold_created_at; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_gold_created_at ON public.gold_features USING btree (created_at DESC);


--
-- Name: ix_gold_feature_version; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_gold_feature_version ON public.gold_features USING btree (feature_version);


--
-- Name: ix_predictions_flight; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_predictions_flight ON public.model_predictions USING btree (flight_number, scheduled_departure) WHERE (flight_number IS NOT NULL);


--
-- Name: ix_predictions_track_time; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_predictions_track_time ON public.model_predictions USING btree (track, predicted_at DESC);


--
-- Name: ix_silver_gold_ready; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_silver_gold_ready ON public.silver_flights USING btree (is_landed, origin_weather_fetched, dest_weather_fetched) WHERE (is_landed AND origin_weather_fetched AND dest_weather_fetched);


--
-- Name: ix_silver_scheduled; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_silver_scheduled ON public.silver_flights USING btree (scheduled_departure);


--
-- Name: ix_silver_weather_pending; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX ix_silver_weather_pending ON public.silver_flights USING btree (origin_weather_fetched, dest_weather_fetched) WHERE ((NOT origin_weather_fetched) OR (NOT dest_weather_fetched));


--
-- Name: experiment_tags experiment_tags_experiment_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.experiment_tags
    ADD CONSTRAINT experiment_tags_experiment_id_fkey FOREIGN KEY (experiment_id) REFERENCES public.experiments(experiment_id);


--
-- Name: datasets fk_datasets_experiment_id_experiments; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.datasets
    ADD CONSTRAINT fk_datasets_experiment_id_experiments FOREIGN KEY (experiment_id) REFERENCES public.experiments(experiment_id) ON DELETE CASCADE;


--
-- Name: trace_info fk_trace_info_experiment_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.trace_info
    ADD CONSTRAINT fk_trace_info_experiment_id FOREIGN KEY (experiment_id) REFERENCES public.experiments(experiment_id);


--
-- Name: trace_request_metadata fk_trace_request_metadata_request_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.trace_request_metadata
    ADD CONSTRAINT fk_trace_request_metadata_request_id FOREIGN KEY (request_id) REFERENCES public.trace_info(request_id) ON DELETE CASCADE;


--
-- Name: trace_tags fk_trace_tags_request_id; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.trace_tags
    ADD CONSTRAINT fk_trace_tags_request_id FOREIGN KEY (request_id) REFERENCES public.trace_info(request_id) ON DELETE CASCADE;


--
-- Name: gold_features gold_features_silver_flight_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.gold_features
    ADD CONSTRAINT gold_features_silver_flight_id_fkey FOREIGN KEY (silver_flight_id) REFERENCES public.silver_flights(id);


--
-- Name: latest_metrics latest_metrics_run_uuid_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.latest_metrics
    ADD CONSTRAINT latest_metrics_run_uuid_fkey FOREIGN KEY (run_uuid) REFERENCES public.runs(run_uuid);


--
-- Name: metrics metrics_run_uuid_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.metrics
    ADD CONSTRAINT metrics_run_uuid_fkey FOREIGN KEY (run_uuid) REFERENCES public.runs(run_uuid);


--
-- Name: model_version_tags model_version_tags_name_version_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.model_version_tags
    ADD CONSTRAINT model_version_tags_name_version_fkey FOREIGN KEY (name, version) REFERENCES public.model_versions(name, version) ON UPDATE CASCADE;


--
-- Name: model_versions model_versions_name_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.model_versions
    ADD CONSTRAINT model_versions_name_fkey FOREIGN KEY (name) REFERENCES public.registered_models(name) ON UPDATE CASCADE;


--
-- Name: params params_run_uuid_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.params
    ADD CONSTRAINT params_run_uuid_fkey FOREIGN KEY (run_uuid) REFERENCES public.runs(run_uuid);


--
-- Name: registered_model_aliases registered_model_alias_name_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.registered_model_aliases
    ADD CONSTRAINT registered_model_alias_name_fkey FOREIGN KEY (name) REFERENCES public.registered_models(name) ON UPDATE CASCADE ON DELETE CASCADE;


--
-- Name: registered_model_tags registered_model_tags_name_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.registered_model_tags
    ADD CONSTRAINT registered_model_tags_name_fkey FOREIGN KEY (name) REFERENCES public.registered_models(name) ON UPDATE CASCADE;


--
-- Name: runs runs_experiment_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.runs
    ADD CONSTRAINT runs_experiment_id_fkey FOREIGN KEY (experiment_id) REFERENCES public.experiments(experiment_id);


--
-- Name: tags tags_run_uuid_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.tags
    ADD CONSTRAINT tags_run_uuid_fkey FOREIGN KEY (run_uuid) REFERENCES public.runs(run_uuid);


--
-- PostgreSQL database dump complete
--

\unrestrict E3txPur9emuPn6bHhFBChV1NMgxFmMWGrpdYjq37RUCccKd3RgeS0JaDlkzOCUz

