-- /fly initial schema. Conventions:
--   * dates are ISO 'YYYY-MM-DD' (local calendar dates where the column says local), times 'HH:MM' local,
--     instants 'YYYY-MM-DDTHH:MM:SSZ' UTC; every local time carries its IANA zone.
--   * tri-state answers are 'yes' / 'no' / 'unknown' (never NULL meaning no).
--   * status separates what happened ('actual') from what is planned ('planned').
--   * provenance on every record: source + created_at/updated_at; consequential changes go to audit_log.
--   * no migration manages its own transaction (db.py wraps each one).

-- ------------------------------------------------------------------ reference data

CREATE TABLE countries (
    code TEXT PRIMARY KEY CHECK (length(code) = 2),
    name TEXT NOT NULL,
    continent TEXT,
    slug TEXT NOT NULL UNIQUE
);

-- Membership with effective dates: SCHENGEN = the states counted as one 90/180 period (Art. 6(1a) SBC);
-- EU = European Union membership. valid_to NULL = still a member.
CREATE TABLE zone_memberships (
    id INTEGER PRIMARY KEY,
    zone TEXT NOT NULL CHECK (zone IN ('SCHENGEN', 'EU')),
    country TEXT NOT NULL REFERENCES countries(code),
    valid_from TEXT NOT NULL CHECK (valid_from GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    valid_to TEXT CHECK (valid_to IS NULL OR valid_to > valid_from),
    basis TEXT NOT NULL,
    note TEXT,
    UNIQUE (zone, country, valid_from)
);

CREATE TABLE airports (
    iata TEXT PRIMARY KEY CHECK (length(iata) = 3 AND iata = upper(iata)),
    icao TEXT,
    name TEXT NOT NULL,
    city TEXT,
    country TEXT NOT NULL REFERENCES countries(code),
    region TEXT,
    lat REAL NOT NULL CHECK (lat BETWEEN -90 AND 90),
    lon REAL NOT NULL CHECK (lon BETWEEN -180 AND 180),
    tz TEXT NOT NULL,
    kind TEXT NOT NULL,
    scheduled INTEGER NOT NULL DEFAULT 0,
    keywords TEXT,
    custom INTEGER NOT NULL DEFAULT 0            -- 1 = added by hand (kept across reference reloads)
);
CREATE INDEX airports_icao ON airports(icao);
CREATE INDEX airports_country ON airports(country);

CREATE TABLE airlines (
    id INTEGER PRIMARY KEY,
    iata TEXT NOT NULL,
    icao TEXT,
    name TEXT NOT NULL,
    country TEXT,
    active INTEGER NOT NULL DEFAULT 1,
    custom INTEGER NOT NULL DEFAULT 0,
    UNIQUE (iata, icao, name)
);
CREATE INDEX airlines_iata ON airlines(iata);

-- Railway stations, ports, land crossings, cities: anything that is not an airport.
CREATE TABLE places (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('station', 'port', 'crossing', 'city', 'other')),
    country TEXT NOT NULL REFERENCES countries(code),
    lat REAL CHECK (lat IS NULL OR lat BETWEEN -90 AND 90),
    lon REAL CHECK (lon IS NULL OR lon BETWEEN -180 AND 180),
    tz TEXT NOT NULL,
    notes TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

-- ------------------------------------------------------------------ travel history

CREATE TABLE trips (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    name_is_auto INTEGER NOT NULL DEFAULT 1,
    status TEXT NOT NULL DEFAULT 'actual' CHECK (status IN ('actual', 'planned')),
    -- Optional explicit dates and destination (planned trips without segments, or a stay with no transport recorded).
    start_date TEXT CHECK (start_date IS NULL OR start_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    end_date TEXT CHECK (end_date IS NULL OR end_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    destination_country TEXT REFERENCES countries(code),
    purpose TEXT,
    notes TEXT,
    confidence TEXT NOT NULL DEFAULT 'verified' CHECK (confidence IN ('verified', 'probable', 'partial', 'needs_review')),
    source TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('manual', 'import', 'ai', 'seed', 'system')),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    CHECK (end_date IS NULL OR start_date IS NULL OR end_date >= start_date)
);
CREATE INDEX trips_status ON trips(status, start_date);

-- What actually happened (or is planned): one movement from A to B.
CREATE TABLE segments (
    id INTEGER PRIMARY KEY,
    trip_id INTEGER REFERENCES trips(id) ON DELETE SET NULL,
    kind TEXT NOT NULL CHECK (kind IN ('flight', 'train', 'ferry', 'bus', 'car', 'walk', 'other')),
    status TEXT NOT NULL DEFAULT 'actual' CHECK (status IN ('actual', 'planned', 'cancelled')),
    origin_airport TEXT REFERENCES airports(iata),
    origin_place_id INTEGER REFERENCES places(id),
    dest_airport TEXT REFERENCES airports(iata),
    dest_place_id INTEGER REFERENCES places(id),
    -- Scheduled (or only known) local times, each with the zone of its end point.
    dep_date TEXT NOT NULL CHECK (dep_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    dep_time TEXT CHECK (dep_time IS NULL OR dep_time GLOB '[0-2][0-9]:[0-5][0-9]'),
    dep_tz TEXT,
    arr_date TEXT CHECK (arr_date IS NULL OR arr_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    arr_time TEXT CHECK (arr_time IS NULL OR arr_time GLOB '[0-2][0-9]:[0-5][0-9]'),
    arr_tz TEXT,
    actual_dep_date TEXT, actual_dep_time TEXT,
    actual_arr_date TEXT, actual_arr_time TEXT,
    dep_utc TEXT,                                  -- derived from the best known departure (actual, else scheduled)
    arr_utc TEXT,
    distance_km REAL,                              -- great-circle, derived when both ends have coordinates
    confidence TEXT NOT NULL DEFAULT 'verified' CHECK (confidence IN ('verified', 'probable', 'partial', 'needs_review')),
    notes TEXT,
    source TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('manual', 'import', 'ai', 'seed', 'system')),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    CHECK (origin_airport IS NULL OR origin_place_id IS NULL),
    CHECK (dest_airport IS NULL OR dest_place_id IS NULL),
    CHECK (kind <> 'flight' OR (origin_place_id IS NULL AND dest_place_id IS NULL)),
    CHECK (arr_date IS NULL OR arr_date >= date(dep_date, '-1 day'))
);
CREATE INDEX segments_trip ON segments(trip_id);
CREATE INDEX segments_dep ON segments(dep_date, dep_time);
CREATE INDEX segments_route ON segments(origin_airport, dest_airport);
CREATE INDEX segments_dest ON segments(dest_airport);

-- Flight details for a segment of kind 'flight'. Every field is optional.
CREATE TABLE flights (
    segment_id INTEGER PRIMARY KEY REFERENCES segments(id) ON DELETE CASCADE,
    flight_number TEXT,                            -- normalised 'AY1332'
    airline_iata TEXT,
    operating_flight_number TEXT,
    operating_airline_iata TEXT,
    aircraft_type TEXT,
    registration TEXT,
    seat TEXT,
    cabin TEXT CHECK (cabin IS NULL OR cabin IN ('economy', 'premium_economy', 'business', 'first', 'other')),
    dep_terminal TEXT, dep_gate TEXT,
    arr_terminal TEXT, arr_gate TEXT,
    booking_reference TEXT,
    ticket_number TEXT
);
CREATE INDEX flights_number ON flights(flight_number);
CREATE INDEX flights_airline ON flights(airline_iata);

-- A connection between two consecutive segments at the same airport/place (a layover).
-- Whether immigration was passed decides whether a Schengen hub counts; 'unknown' stays unknown.
CREATE TABLE connections (
    id INTEGER PRIMARY KEY,
    in_segment_id INTEGER NOT NULL UNIQUE REFERENCES segments(id) ON DELETE CASCADE,
    out_segment_id INTEGER NOT NULL UNIQUE REFERENCES segments(id) ON DELETE CASCADE,
    passed_immigration TEXT NOT NULL DEFAULT 'unknown' CHECK (passed_immigration IN ('yes', 'no', 'unknown')),
    left_airport TEXT NOT NULL DEFAULT 'unknown' CHECK (left_airport IN ('yes', 'no', 'unknown')),
    overnight TEXT NOT NULL DEFAULT 'unknown' CHECK (overnight IN ('yes', 'no', 'unknown')),
    notes TEXT,
    confidence TEXT NOT NULL DEFAULT 'verified' CHECK (confidence IN ('verified', 'probable', 'partial', 'needs_review')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    CHECK (in_segment_id <> out_segment_id)
);

-- Where immigration actually happened. Recorded events override what is derived from segments:
-- an event linked to a segment replaces that segment's derived crossing ('none' = no crossing happened there).
CREATE TABLE border_events (
    id INTEGER PRIMARY KEY,
    trip_id INTEGER REFERENCES trips(id) ON DELETE CASCADE,
    segment_id INTEGER REFERENCES segments(id) ON DELETE CASCADE,
    segment_side TEXT CHECK (segment_side IS NULL OR segment_side IN ('departure', 'arrival')),
    zone TEXT NOT NULL DEFAULT 'SCHENGEN' CHECK (zone IN ('SCHENGEN')),
    kind TEXT NOT NULL CHECK (kind IN ('entry', 'exit', 'none')),
    local_date TEXT NOT NULL CHECK (local_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    local_time TEXT CHECK (local_time IS NULL OR local_time GLOB '[0-2][0-9]:[0-5][0-9]'),
    tz TEXT,
    airport TEXT REFERENCES airports(iata),
    place_id INTEGER REFERENCES places(id),
    country TEXT REFERENCES countries(code),
    status TEXT NOT NULL DEFAULT 'actual' CHECK (status IN ('actual', 'planned')),
    confidence TEXT NOT NULL DEFAULT 'verified' CHECK (confidence IN ('verified', 'probable', 'partial', 'needs_review')),
    verified_on TEXT,
    notes TEXT,
    source TEXT NOT NULL DEFAULT 'manual' CHECK (source IN ('manual', 'import', 'ai', 'seed', 'system')),
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    CHECK ((segment_id IS NULL) = (segment_side IS NULL)),
    CHECK (kind <> 'none' OR segment_id IS NOT NULL)
);
CREATE INDEX border_events_date ON border_events(local_date);
CREATE INDEX border_events_trip ON border_events(trip_id);
CREATE UNIQUE INDEX border_events_segment ON border_events(segment_id, segment_side, zone) WHERE segment_id IS NOT NULL;

-- ------------------------------------------------------------------ evidence

CREATE TABLE evidence (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('booking_email', 'boarding_pass', 'screenshot', 'pdf', 'passport_stamp',
                                       'ees_check', 'calendar', 'spreadsheet', 'memory', 'note', 'other')),
    title TEXT NOT NULL,
    reference TEXT,                                -- e.g. email subject or search terms, a file location elsewhere
    file_sha256 TEXT,                              -- stored once under var/evidence/<sha256>
    file_name TEXT,
    file_type TEXT,
    file_size INTEGER,
    notes TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE TABLE evidence_links (
    evidence_id INTEGER NOT NULL REFERENCES evidence(id) ON DELETE CASCADE,
    entity TEXT NOT NULL CHECK (entity IN ('trip', 'segment', 'border_event', 'connection', 'reconciliation')),
    entity_id INTEGER NOT NULL,
    PRIMARY KEY (evidence_id, entity, entity_id)
);
CREATE INDEX evidence_links_entity ON evidence_links(entity, entity_id);

-- ------------------------------------------------------------------ rules profile

-- Only what the calculation needs. No passport numbers or other identity data.
CREATE TABLE profile_periods (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('short_stay_rule_applies', 'residence_permit', 'long_stay_visa', 'free_movement', 'other_exempt')),
    country TEXT REFERENCES countries(code),        -- issuing state for permits and visas
    valid_from TEXT NOT NULL,
    valid_to TEXT,
    note TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    CHECK (valid_to IS NULL OR valid_to >= valid_from)
);

-- Manual comparison with the official EES "check how long you can stay" tool.
CREATE TABLE reconciliations (
    id INTEGER PRIMARY KEY,
    checked_on TEXT NOT NULL,
    query_kind TEXT NOT NULL CHECK (query_kind IN ('remaining_today', 'entry_on', 'stay_between')),
    entry_date TEXT,
    exit_date TEXT,
    official_answer TEXT CHECK (official_answer IS NULL OR official_answer IN ('ok', 'not_ok')),
    official_days INTEGER,
    fly_days_low INTEGER,
    fly_days_high INTEGER,
    engine_version TEXT NOT NULL,
    notes TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

-- ------------------------------------------------------------------ intake (imports and AI candidates)

-- Everything that arrives from outside (spreadsheet, JSON paste, AI) lands here first as a bundle in the
-- /fly JSON schema. Nothing becomes history until it is approved. The submitted payload is immutable.
CREATE TABLE candidates (
    id INTEGER PRIMARY KEY,
    channel TEXT NOT NULL CHECK (channel IN ('spreadsheet', 'json', 'ai')),
    label TEXT,
    payload TEXT NOT NULL,
    edited TEXT,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected')),
    report TEXT,                                   -- validation + duplicate report (JSON) at last check
    result TEXT,                                   -- ids created on approval (JSON)
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    decided_at TEXT
);
CREATE TRIGGER candidates_payload_immutable BEFORE UPDATE OF payload ON candidates
BEGIN SELECT RAISE(ABORT, 'candidate payload is immutable'); END;
CREATE TRIGGER candidates_decision_final BEFORE UPDATE OF status ON candidates
WHEN OLD.status <> 'pending' BEGIN SELECT RAISE(ABORT, 'candidate decisions are final'); END;

-- ------------------------------------------------------------------ housekeeping

CREATE TABLE audit_log (
    id INTEGER PRIMARY KEY,
    at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    entity TEXT NOT NULL,
    entity_id INTEGER,
    action TEXT NOT NULL CHECK (action IN ('create', 'update', 'delete')),
    changes TEXT NOT NULL,                         -- JSON {field: [old, new]} (full old row on delete)
    source TEXT NOT NULL CHECK (source IN ('manual', 'import', 'ai', 'seed', 'system')),
    schengen_effect TEXT                           -- e.g. '+1 day (used on 2026-10-19: 41 -> 42)'
);
CREATE INDEX audit_entity ON audit_log(entity, entity_id);
CREATE TRIGGER audit_append_only_u BEFORE UPDATE ON audit_log BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;
CREATE TRIGGER audit_append_only_d BEFORE DELETE ON audit_log BEGIN SELECT RAISE(ABORT, 'audit log is append-only'); END;

CREATE TABLE settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

CREATE TABLE sessions (
    id_hash TEXT PRIMARY KEY,
    csrf TEXT NOT NULL,
    created_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    expires_at TEXT NOT NULL
);
