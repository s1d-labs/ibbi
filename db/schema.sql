-- IBBI crawl in Postgres (ws_ansh, schema ibbi). Safe to run again: creates only what is missing.
-- Parents keyed by the site's ids; nested lists in child tables keyed by (parent, position in the list).
create schema if not exists ibbi;

create table if not exists ibbi.debtors (                       -- ibbi-debtors.jsonl, one row per company
    cin                     text primary key,                   -- CIN, or LLPIN for LLPs (as IBBI writes it)
    name                    text not null,
    process_initiated       text,                               -- CIRP, LIQUIDATOR, Voluntary Liquidation, PPIRP
    applicant               text,
    sector                  text,                               -- always empty on IBBI
    assignment_not_approved boolean not null default false,     -- IBBI shows no details yet
    incomplete              text[],                             -- tabs that didn't load
    loaded_at               timestamptz not null default now()
);

create table if not exists ibbi.debtor_claims (                 -- data.claims_list: the company's rows on the claims list
    cin               text not null references ibbi.debtors on delete cascade,
    seq               int not null,
    process           text,                                     -- CIRP / Liquidation
    professional      text,                                     -- IRP, RP or liquidator
    latest_claim_date date,
    claims_url        text,                                     -- claims summary page (in ibbi.docs, kind 'claims')
    list_page         text,
    primary key (cin, seq)
);

create table if not exists ibbi.debtor_processes (              -- data.processes
    cin  text not null references ibbi.debtors on delete cascade,
    seq  int not null,
    icd  date,                                                  -- insolvency commencement date
    primary key (cin, seq)
);

create table if not exists ibbi.debtor_professionals (          -- data.processes[].professionals
    cin             text not null,
    process_seq     int not null,
    seq             int not null,
    name            text,
    registration_no text,
    role            text,                                       -- IRP, RP, Liquidator, Deemed RP, ...
    primary key (cin, process_seq, seq),
    foreign key (cin, process_seq) references ibbi.debtor_processes on delete cascade
);

create table if not exists ibbi.debtor_announcements (          -- data.announcements: the company's public announcements
    cin                     text not null references ibbi.debtors on delete cascade,
    seq                     int not null,
    date                    date,
    last_date_of_submission date,
    type                    text,
    applicant               text,
    professional            text,
    professional_address    text,
    pdf                     text,                               -- = ibbi.docs.url
    remarks                 text,
    primary key (cin, seq)
);

create table if not exists ibbi.debtor_orders (                 -- data.orders: NCLT / NCLAT / SC / HC orders
    cin     text not null references ibbi.debtors on delete cascade,
    seq     int not null,
    date    date,
    court   text,
    bench   text,
    subject text,                                               -- includes case numbers
    remarks text,                                               -- outcome, free text (ADMITTED, LIQUIDATION, ...)
    pdf     text,                                               -- = ibbi.docs.url
    primary key (cin, seq)
);

create table if not exists ibbi.announcements (                 -- ibbi-announcements.jsonl, the site-wide list
    id                      text primary key,                   -- hash of PDF link + company name
    type                    text,
    date                    date,
    last_date_of_submission date,
    corporate_debtor        text,                               -- name only, no CIN on this list
    applicant               text,
    professional            text,
    pdf                     text,                               -- = ibbi.docs.url
    remarks                 text,
    loaded_at               timestamptz not null default now()
);

create table if not exists ibbi.docs (                          -- data/docs/manifest.jsonl: one row per document URL (last attempt)
    url          text primary key,
    kind         text not null,                                 -- announcement, order, claims
    priority     int,                                           -- 0 = name-only Form A and claims pages, 1 = status orders etc.
    status       int,                                           -- HTTP status of the last attempt (0 = connection error)
    content_type text,
    path         text,                                          -- under data/docs/
    bytes        bigint,                                        -- as served (claims pages are stored gzipped)
    sha256       text,                                          -- of the bytes as served
    html_instead boolean,                                       -- an HTML page where a document was expected
    error        text,
    bucket_key   text,                                          -- from-box/ibbi/data/docs/<path>
    in_bucket    boolean,                                       -- bucket_key listed in the bucket when loaded
    loaded_at    timestamptz not null default now()
);

create index if not exists debtor_orders_pdf on ibbi.debtor_orders (pdf);
create index if not exists debtor_announcements_pdf on ibbi.debtor_announcements (pdf);
create index if not exists announcements_pdf on ibbi.announcements (pdf);
create index if not exists debtors_name on ibbi.debtors (lower(name));
create index if not exists announcements_debtor on ibbi.announcements (lower(corporate_debtor));
