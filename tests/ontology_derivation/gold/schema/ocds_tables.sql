-- OD-9: a relational layout of the Open Contracting Data Standard (OCDS 1.1) release, written by hand for the schema
-- importer's exact-match eval. Objects are tables, fields are columns, references are foreign keys, and the closed
-- codelists (tenderStatus, method, awardStatus, contractStatus) are CHECK constraints or an ENUM type.

CREATE TYPE procurement_method AS ENUM ('open', 'selective', 'limited', 'direct');

CREATE TABLE organization (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    legal_name TEXT,
    country_name TEXT
);
COMMENT ON TABLE organization IS 'A party taking part in a contracting process';

CREATE TABLE tender (
    id TEXT PRIMARY KEY,
    title TEXT,
    status TEXT CHECK (status IN ('planning', 'planned', 'active', 'cancelled', 'unsuccessful', 'complete', 'withdrawn')),
    procurement_method procurement_method,
    value_amount NUMERIC(18, 2),
    tender_period_end_date TIMESTAMP,
    procuring_entity_id TEXT REFERENCES organization (id)
);
COMMENT ON TABLE tender IS 'The activities undertaken to enter into a contract';

CREATE TABLE lot (
    id TEXT PRIMARY KEY,
    title TEXT,
    value_amount NUMERIC(18, 2),
    tender_id TEXT NOT NULL,
    FOREIGN KEY (tender_id) REFERENCES tender (id)
);

CREATE TABLE award (
    id TEXT PRIMARY KEY,
    status TEXT CHECK (status IN ('pending', 'active', 'cancelled', 'unsuccessful')),
    award_date DATE,
    tender_id TEXT REFERENCES tender (id)
);

CREATE TABLE award_supplier (
    award_id TEXT REFERENCES award (id),
    supplier_id TEXT REFERENCES organization (id),
    PRIMARY KEY (award_id, supplier_id)
);

CREATE TABLE contract (
    id TEXT PRIMARY KEY,
    status TEXT CHECK (status IN ('pending', 'active', 'cancelled', 'terminated')),
    date_signed DATE,
    award_id TEXT,
    CONSTRAINT contract_award FOREIGN KEY (award_id) REFERENCES award (id)
);
