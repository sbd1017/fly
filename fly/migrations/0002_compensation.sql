-- Flight-disruption compensation (EU261 / UK261). See docs/COMPENSATION.md.
--   * Eligibility, regime, delay, distance band and amount are DERIVED on every request and never stored.
--   * Stored here: reference data (where each regulation applies, and which state licensed a carrier, both with
--     effective dates) and what only you can know (what happened, and what you did about it).

-- Where each regulation applies, with dates. EU261 also covers every EU member (zone_memberships zone 'EU',
-- from 17 Feb 2005); these rows add what that table doesn't hold (EEA, Switzerland, outermost regions with
-- their own codes, the UK during the transition period) and UK261's territory. valid_to = first day outside.
CREATE TABLE comp_territories (
    id INTEGER PRIMARY KEY,
    regime TEXT NOT NULL CHECK (regime IN ('EU261', 'UK261')),
    country TEXT NOT NULL REFERENCES countries(code),
    valid_from TEXT NOT NULL CHECK (valid_from GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    valid_to TEXT CHECK (valid_to IS NULL OR valid_to > valid_from),
    basis TEXT NOT NULL,
    note TEXT,
    UNIQUE (regime, country, valid_from)
);

-- The state that licensed an airline (Regulation (EC) No 1008/2008 operating licence), by IATA code, with dates.
-- Decides "Community / Union carrier" and "UK air carrier". custom = 1: added by hand, kept across reloads.
CREATE TABLE carriers (
    id INTEGER PRIMARY KEY,
    iata TEXT NOT NULL,
    name TEXT NOT NULL,
    licence_country TEXT NOT NULL REFERENCES countries(code),
    valid_from TEXT,
    valid_to TEXT CHECK (valid_to IS NULL OR valid_from IS NULL OR valid_to > valid_from),
    basis TEXT NOT NULL,
    note TEXT,
    custom INTEGER NOT NULL DEFAULT 0,
    UNIQUE (iata, valid_from)
);
CREATE INDEX carriers_iata ON carriers(iata);

-- Whether two connected flights were bought as one booking (one "journey" for EU261 and UK261 Art. 3(1A)).
ALTER TABLE connections ADD COLUMN single_booking TEXT NOT NULL DEFAULT 'unknown'
    CHECK (single_booking IN ('yes', 'no', 'unknown'));

-- What happened to one flight, as you remember it. Scheduled and actual times stay on segments
-- (arr_* = scheduled, actual_arr_* = when the doors opened). Every answer may stay unknown.
CREATE TABLE disruptions (
    segment_id INTEGER PRIMARY KEY REFERENCES segments(id) ON DELETE CASCADE,
    disrupted TEXT NOT NULL DEFAULT 'unknown' CHECK (disrupted IN ('yes', 'no', 'unknown')),
    denied_boarding TEXT NOT NULL DEFAULT 'unknown' CHECK (denied_boarding IN ('yes', 'no', 'unknown')),
    volunteered TEXT NOT NULL DEFAULT 'unknown' CHECK (volunteered IN ('yes', 'no', 'unknown')),
    -- Cancellation (segments.status = 'cancelled'): the local date you were told.
    notified_on TEXT CHECK (notified_on IS NULL OR notified_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    rerouted TEXT NOT NULL DEFAULT 'unknown' CHECK (rerouted IN ('yes', 'no', 'unknown')),
    -- The replacement: local departure at the original airport, local arrival at the final destination.
    reroute_dep_date TEXT CHECK (reroute_dep_date IS NULL OR reroute_dep_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    reroute_dep_time TEXT CHECK (reroute_dep_time IS NULL OR reroute_dep_time GLOB '[0-2][0-9]:[0-5][0-9]'),
    reroute_arr_date TEXT CHECK (reroute_arr_date IS NULL OR reroute_arr_date GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    reroute_arr_time TEXT CHECK (reroute_arr_time IS NULL OR reroute_arr_time GLOB '[0-2][0-9]:[0-5][0-9]'),
    airline_reason TEXT,
    extraordinary_claimed TEXT NOT NULL DEFAULT 'unknown' CHECK (extraordinary_claimed IN ('yes', 'no', 'unknown')),
    -- Your answer when the reference list doesn't know the operating airline's licensing state.
    carrier_licence_country TEXT REFERENCES countries(code),
    notes TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);

-- What you did: a claim and its outcome. The state is only ever entered by hand; "possible",
-- "not eligible" and "needs info" are derived and never stored. A claim outlives a deleted journey.
CREATE TABLE claims (
    id INTEGER PRIMARY KEY,
    segment_id INTEGER REFERENCES segments(id) ON DELETE SET NULL,
    regime TEXT NOT NULL CHECK (regime IN ('EU261', 'UK261', 'other')),
    status TEXT NOT NULL CHECK (status IN ('claimed', 'paid', 'rejected', 'withdrawn')),
    claimed_on TEXT CHECK (claimed_on IS NULL OR claimed_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    against TEXT,                                  -- who the claim was sent to (operating airline, ADR body, court)
    reference TEXT,
    currency TEXT CHECK (currency IS NULL OR currency IN ('EUR', 'GBP')),
    amount_claimed REAL CHECK (amount_claimed IS NULL OR amount_claimed >= 0),
    outcome_on TEXT CHECK (outcome_on IS NULL OR outcome_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
    amount_paid REAL CHECK (amount_paid IS NULL OR amount_paid >= 0),
    notes TEXT,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
);
CREATE INDEX claims_segment ON claims(segment_id);
