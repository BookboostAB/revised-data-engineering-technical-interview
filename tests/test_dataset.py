"""Checks for the synthetic dataset. The answer key is not in this repo."""

from __future__ import annotations

import csv
import shutil
import sys
import zipfile
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import generate_dataset as gen  # noqa: E402

DATA = ROOT / "data"
CSV_FILES = [
    "properties.csv",
    "guests.csv",
    "guest_emails.csv",
    "guest_phones.csv",
    "reservations.csv",
    "reservation_guests.csv",
]
HEADERS = {
    "properties.csv": [
        "property_uuid",
        "property_name",
        "property_group_uuid",
        "property_group_name",
        "city",
        "country_code",
        "currency",
        "timezone",
        "opened_on",
    ],
    "guests.csv": [
        "guest_uuid",
        "first_name",
        "last_name",
        "date_of_birth",
        "language_code",
        "country_code",
        "created_at",
        "updated_at",
    ],
    "guest_emails.csv": ["guest_email_uuid", "guest_uuid", "email", "is_primary", "created_at"],
    "guest_phones.csv": [
        "guest_phone_uuid",
        "guest_uuid",
        "phone_number",
        "raw_phone",
        "is_primary",
        "created_at",
    ],
    "reservations.csv": [
        "reservation_uuid",
        "property_uuid",
        "status",
        "booked_on",
        "arrival_date",
        "departure_date",
        "adults",
        "children",
        "currency",
        "total_gross_amount",
        "total_net_amount",
        "room_type",
        "source_reservation_id",
        "created_at",
        "updated_at",
    ],
    "reservation_guests.csv": [
        "reservation_guest_uuid",
        "reservation_uuid",
        "guest_uuid",
        "is_primary",
        "role",
        "created_at",
    ],
}
STANDARD_STATUS = {
    "confirmed",
    "checked_in",
    "checked_out",
    "cancelled",
    "no_show",
    "tentative",
    "optional",
}


def connect():
    con = duckdb.connect()
    con.execute(
        f"""
        CREATE VIEW properties AS SELECT * FROM read_csv('{(DATA / "properties.csv").as_posix()}', header=true);
        CREATE VIEW guests AS SELECT * FROM read_csv('{(DATA / "guests.csv").as_posix()}', header=true);
        CREATE VIEW emails AS SELECT * FROM read_csv('{(DATA / "guest_emails.csv").as_posix()}', header=true,
            types={{'is_primary': 'BOOLEAN'}});
        CREATE VIEW phones AS SELECT * FROM read_csv('{(DATA / "guest_phones.csv").as_posix()}', header=true,
            types={{'is_primary': 'BOOLEAN'}});
        CREATE VIEW reservations AS SELECT * FROM read_csv('{(DATA / "reservations.csv").as_posix()}', header=true,
            types={{
              'booked_on': 'DATE',
              'arrival_date': 'DATE',
              'departure_date': 'DATE',
              'total_gross_amount': 'DECIMAL(18,2)',
              'total_net_amount': 'DECIMAL(18,2)'
            }});
        CREATE VIEW links AS SELECT * FROM read_csv('{(DATA / "reservation_guests.csv").as_posix()}', header=true,
            types={{'is_primary': 'BOOLEAN'}});
        """
    )
    return con


def test_seed_and_row_counts():
    assert gen.SEED == 20261117
    con = connect()
    counts = {
        "properties": 8,
        "guests": 7917,
        "emails": 10119,
        "phones": 8855,
        "reservations": 10000,
        "links": 10433,
    }
    for name, expected in counts.items():
        assert con.execute(f"SELECT count(*) FROM {name}").fetchone()[0] == expected


def test_headers_and_line_endings():
    for name, header in HEADERS.items():
        path = DATA / name
        raw = path.read_bytes()
        assert raw.endswith(b"\n")
        assert b"\r" not in raw
        assert not raw.startswith(b"\xef\xbb\xbf")
        with path.open(newline="") as handle:
            assert next(csv.reader(handle)) == header


def test_kept_issues_for_the_questions():
    con = connect()
    duplicates = con.execute(
        """
        SELECT count(*), min(gap), max(gap)
        FROM (
          SELECT max(total_gross_amount) - min(total_gross_amount) AS gap
          FROM reservations
          GROUP BY reservation_uuid
          HAVING count(*) > 1
        )
        """
    ).fetchone()
    assert duplicates == (10, 15, 15)

    assert con.execute(
        """
        SELECT count(*) FROM reservations
        WHERE status = 'cancelled' AND total_gross_amount > 0
        """
    ).fetchone()[0] == 1600
    assert con.execute(
        """
        SELECT count(*) FROM reservations
        WHERE status = 'no_show' AND total_gross_amount > 0
        """
    ).fetchone()[0] == 17
    assert con.execute(
        "SELECT count(*) FROM reservations WHERE total_gross_amount IS NULL"
    ).fetchone()[0] == 9
    assert con.execute(
        "SELECT count(*) FROM reservations WHERE total_net_amount IS NULL"
    ).fetchone()[0] == 8

    assert con.execute(
        """
        SELECT count(*) FROM (
          SELECT DISTINCT reservation_uuid FROM reservations
          EXCEPT
          SELECT DISTINCT reservation_uuid FROM links
        )
        """
    ).fetchone()[0] == 50
    shape = con.execute(
        """
        WITH per_res AS (
          SELECT count(*) FILTER (WHERE is_primary) AS primaries,
                 count(*) FILTER (WHERE role = 'booker' AND NOT is_primary) AS bookers
          FROM links
          GROUP BY reservation_uuid
        )
        SELECT
          count(*) FILTER (WHERE primaries >= 2),
          count(*) FILTER (WHERE primaries = 0),
          sum(bookers)
        FROM per_res
        """
    ).fetchone()
    assert shape == (12, 17, 21)
    assert con.execute(
        """
        SELECT count(*) FROM guests
        WHERE guest_uuid NOT IN (SELECT guest_uuid FROM links)
        """
    ).fetchone()[0] == 572

    negative = con.execute(
        """
        SELECT count(*),
               count(*) FILTER (WHERE strftime(arrival_date, '%Y-%m') = '2026-03'),
               count(*) FILTER (WHERE status IN ('confirmed', 'checked_in', 'checked_out'))
        FROM reservations
        WHERE booked_on > arrival_date
        """
    ).fetchone()
    assert negative == (25, 25, 25)
    empty_booked = con.execute(
        """
        SELECT count(*),
               count(*) FILTER (WHERE status IN ('confirmed', 'checked_in', 'checked_out'))
        FROM reservations
        WHERE booked_on IS NULL
        """
    ).fetchone()
    assert empty_booked == (18, 18)


def test_removed_issues_are_gone():
    con = connect()
    assert con.execute(
        """
        SELECT count(*) FROM (
          SELECT source_reservation_id
          FROM reservations
          GROUP BY 1
          HAVING count(DISTINCT reservation_uuid) > 1
        )
        """
    ).fetchone()[0] == 0
    assert con.execute(
        """
        SELECT count(*) FROM reservations
        WHERE property_uuid NOT IN (SELECT property_uuid FROM properties)
        """
    ).fetchone()[0] == 0
    assert con.execute(
        """
        SELECT count(*) FROM links
        WHERE reservation_uuid NOT IN (SELECT reservation_uuid FROM reservations)
           OR guest_uuid NOT IN (SELECT guest_uuid FROM guests)
        """
    ).fetchone()[0] == 0
    assert con.execute(
        """
        SELECT count(*) FROM (
          SELECT reservation_uuid, guest_uuid
          FROM links
          GROUP BY 1, 2
          HAVING count(*) > 1
        )
        """
    ).fetchone()[0] == 0
    assert con.execute(
        """
        SELECT count(*) FROM reservations
        WHERE date_diff('day', arrival_date, departure_date) < 1
           OR status NOT IN (SELECT unnest(?))
           OR (total_net_amount > total_gross_amount)
        """,
        [list(STANDARD_STATUS)],
    ).fetchone()[0] == 0
    assert con.execute(
        """
        SELECT count(*) FROM emails
        WHERE guest_uuid NOT IN (SELECT guest_uuid FROM guests)
           OR email <> lower(trim(email))
        """
    ).fetchone()[0] == 0
    assert con.execute(
        """
        SELECT count(*) FROM guests
        WHERE date_of_birth IS NULL
           OR country_code IS NULL
           OR country_code = ''
           OR first_name <> trim(first_name)
           OR last_name <> trim(last_name)
           OR guest_uuid NOT IN (SELECT guest_uuid FROM emails)
           OR guest_uuid NOT IN (SELECT guest_uuid FROM phones)
        """
    ).fetchone()[0] == 0
    assert con.execute(
        """
        SELECT count(*) - count(DISTINCT first_name || '|' || last_name) FROM guests
        """
    ).fetchone()[0] == 0
    for table in ("emails", "phones"):
        bad = con.execute(
            f"""
            WITH per_guest AS (
              SELECT guest_uuid, count(*) FILTER (WHERE is_primary) AS primaries
              FROM {table}
              GROUP BY 1
            )
            SELECT count(*) FROM per_guest WHERE primaries <> 1
            """
        ).fetchone()[0]
        assert bad == 0
    assert con.execute(
        "SELECT count(*) FROM phones WHERE phone_number NOT LIKE '+990555%'"
    ).fetchone()[0] == 0
    assert con.execute(
        """
        SELECT count(*) FROM reservations
        WHERE status = 'checked_in' AND departure_date < DATE '2026-11-01'
        """
    ).fetchone()[0] == 0


def test_zip_matches_the_files():
    zip_path = DATA / "bookboost_guest_data.zip"
    with zipfile.ZipFile(zip_path) as archive:
        assert archive.namelist() == gen.ZIP_NAMES
        for name in gen.ZIP_NAMES:
            source = ROOT / "README.md" if name == "README.md" else DATA / name
            assert archive.read(name) == source.read_bytes()


def test_generator_is_deterministic(tmp_path):
    shutil.copy(ROOT / "README.md", tmp_path / "README.md")
    gen.generate(tmp_path)
    again = tmp_path / "again"
    again.mkdir()
    shutil.copy(ROOT / "README.md", again / "README.md")
    gen.generate(again)
    for name in CSV_FILES:
        committed = (DATA / name).read_bytes()
        assert (tmp_path / "data" / name).read_bytes() == committed
        assert (again / "data" / name).read_bytes() == committed
    with zipfile.ZipFile(tmp_path / "data" / "bookboost_guest_data.zip") as archive:
        for name in gen.ZIP_NAMES:
            source = ROOT / "README.md" if name == "README.md" else DATA / name
            assert archive.read(name) == source.read_bytes()
