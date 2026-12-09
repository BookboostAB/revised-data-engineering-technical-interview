"""Build the synthetic guest and reservation files.

The seed is 20261117. The same seed and the pinned Faker version write the
same files. Run ``make data`` from the repository root.

Properties stay at 8 hotels. The other tables scale from the previous file
(12,000 reservation rows) to 10,000 reservation rows.

Kept data issues, and the question that needs each one:

- 10 reservation ids have two versions (reservations.reservation_uuid).
  The older row is 15.00 EUR higher. Question 1 and question 3.
- 1,600 cancelled rows and 17 no-show rows keep a positive gross amount.
  Question 1, question 3, and question 4.
- 9 rows have an empty gross amount. 8 other rows have an empty net amount.
  Question 1.
- 50 reservations have no guest link. Question 1 and question 2.
- 12 reservations have two primary guests. Question 1.
- 17 reservations have guests and no primary guest. Question 1.
- 21 reservations have a booker who is not the primary guest. Question 1.
- 572 guests have no reservation. Question 2.
- 25 reservations have booked_on after arrival_date. All arrive in March 2026.
  Question 4.
- 18 reservations have an empty booked_on. Question 4.

Removed on purpose: shared source ids, unknown properties, orphan links,
duplicate links, contact-data defects, duplicate people, padded names,
missing birth dates, missing countries, stays of zero nights, stays that
depart before arrival, non-standard status text, stale checked-in status,
net above gross, and the extreme amount rows.
"""

from __future__ import annotations

import calendar
import csv
import random
import re
import unicodedata
import uuid
import zipfile
from datetime import date, datetime, time, timedelta
from pathlib import Path

from faker import Faker

SEED = 20261117
NAMESPACE = uuid.UUID("8f3c1a0e-7b24-5d19-9c6e-2a1b0f4e8d77")

N_DISTINCT_RESERVATIONS = 9990
N_DUPLICATE_VERSIONS = 10
N_RESERVATION_ROWS = N_DISTINCT_RESERVATIONS + N_DUPLICATE_VERSIONS
N_GUESTS = 7917
N_EMAILS = 10119
N_PHONES = 8855
N_LINKS = 10433

N_NO_LINK = 50
N_TWO_PRIMARY = 12
N_NO_PRIMARY_PAIR = 16
N_NO_PRIMARY_FOUR = 1
N_BOOKER = 21
N_FIVE_GUEST = 7
N_THREE_GUEST = 72
N_TWO_GUEST = 269

N_NEGATIVE_LEAD = 25
N_NULL_BOOKED = 18
N_NULL_GROSS = 9
N_NULL_NET = 8
N_CANCELLED = 2000
N_CANCELLED_ZERO = 400
N_NO_SHOW = 42
N_NO_SHOW_ZERO = 25
N_CHECKED_IN = 62
N_TENTATIVE = 67
N_OPTIONAL = 33
N_CONFIRMED = 506
N_CHECKED_OUT = 7280

GUESTS_WITH_NO_RESERVATION = 572
SECOND_EMAILS = N_EMAILS - N_GUESTS
SECOND_PHONES = N_PHONES - N_GUESTS

SPEND_START = date(2026, 1, 1)
SPEND_END = date(2026, 7, 31)
CHECKED_IN_DEPARTURE_FROM = date(2026, 11, 1)
LAST_DEPARTURE = date(2026, 12, 31)

# Arrival-month weights from the previous 12,000-row file.
MONTH_WEIGHTS = [
    (2025, 6, 729),
    (2025, 7, 772),
    (2025, 8, 716),
    (2025, 9, 658),
    (2025, 10, 601),
    (2025, 11, 543),
    (2025, 12, 611),
    (2026, 1, 490),
    (2026, 2, 490),
    (2026, 3, 574),
    (2026, 4, 600),
    (2026, 5, 686),
    (2026, 6, 705),
    (2026, 7, 774),
    (2026, 8, 702),
    (2026, 9, 685),
    (2026, 10, 591),
    (2026, 11, 510),
    (2026, 12, 563),
]

LANGUAGE_WEIGHTS = [
    ("en", 1710),
    ("de", 1520),
    ("nl", 1330),
    ("fr", 1140),
    ("es", 1140),
    ("pt", 950),
    ("sv", 950),
    ("da", 760),
]
COUNTRY_WEIGHTS = [
    ("NL", 1683),
    ("DE", 1495),
    ("FR", 1310),
    ("ES", 1122),
    ("BE", 1121),
    ("PT", 935),
    ("SE", 934),
    ("DK", 748),
]

# Some properties store net equal to gross. Others store net at 90 percent.
NET_RATIO = {
    "Atelier Nord": 100,
    "Hotel Lindenhof": 100,
    "Ostend Atelier": 100,
    "Riverglass": 100,
    "Casa Mar": 90,
    "Pont Neuf Rooms": 90,
    "Sable House": 90,
    "The Grey Quay": 90,
}

NIGHTS_BY_PROPERTY = {
    "Hotel Lindenhof": [(1, 45), (2, 35), (3, 15), (4, 5)],
    "The Grey Quay": [(2, 20), (3, 22), (4, 18), (5, 14), (6, 10), (7, 8), (8, 4), (14, 3), (21, 1)],
}
NIGHTS_OTHER = [(1, 41), (2, 32), (3, 12), (4, 5), (5, 3), (6, 2), (7, 2), (8, 1), (10, 1), (12, 1)]

RATE_CENTS = {
    "Classic": 8800,
    "Superior": 12500,
    "Suite": 19000,
    "Family": 15500,
}

PROPERTIES_TEXT = """\
property_uuid,property_name,property_group_uuid,property_group_name,city,country_code,currency,timezone,opened_on
33e6ee3b-3f74-5ec1-a33a-f4a014f46dee,Hotel Lindenhof,48897365-d700-513a-aeb0-6fa9816e8bd8,Lindenhof Hotels,Amsterdam,NL,EUR,Europe/Amsterdam,2014-04-01
4994ca68-a124-56df-9889-4337dbb2c7dd,Sable House,4caa7148-b46e-51ae-a434-8bc2671810cb,Sable and Co,Berlin,DE,EUR,Europe/Berlin,2013-11-01
4db43e8e-fc91-571f-b0b9-808f65816054,Atelier Nord,48897365-d700-513a-aeb0-6fa9816e8bd8,Lindenhof Hotels,Stockholm,SE,EUR,Europe/Stockholm,2015-02-01
5ff35c1a-0653-5020-bf61-e35fcabd955a,Casa Mar,48897365-d700-513a-aeb0-6fa9816e8bd8,Lindenhof Hotels,Lisbon,PT,EUR,Europe/Lisbon,2016-06-15
8d51078e-6238-5ba0-a46c-597181bea9fd,Riverglass,4caa7148-b46e-51ae-a434-8bc2671810cb,Sable and Co,Lyon,FR,EUR,Europe/Paris,2017-05-01
92b48bc1-4c40-595f-84ee-3cc5f68baad9,Pont Neuf Rooms,4caa7148-b46e-51ae-a434-8bc2671810cb,Sable and Co,Paris,FR,EUR,Europe/Paris,2012-03-01
a744ff6b-3985-55d2-a060-bc1ac04a6e2d,Ostend Atelier,4caa7148-b46e-51ae-a434-8bc2671810cb,Sable and Co,Ghent,BE,EUR,Europe/Brussels,2019-01-15
f6cc0068-4142-559c-9dc3-1ea3d0157416,The Grey Quay,48897365-d700-513a-aeb0-6fa9816e8bd8,Lindenhof Hotels,Copenhagen,DK,EUR,Europe/Copenhagen,2018-09-01
"""

ZIP_NAMES = [
    "README.md",
    "properties.csv",
    "guests.csv",
    "guest_emails.csv",
    "guest_phones.csv",
    "reservations.csv",
    "reservation_guests.csv",
]

ROOT = Path(__file__).resolve().parents[1]


def uid(kind: str, number: int) -> str:
    return str(uuid.uuid5(NAMESPACE, f"bookboost:{kind}:{number}"))


def allocate(weights: list[tuple], total: int) -> list:
    """Spread integer weights across ``total`` slots. Largest remainder wins a tie by list order."""
    weight_sum = sum(weight for _, weight in weights)
    exact = [(key, total * weight / weight_sum) for key, weight in weights]
    counts = {key: int(value) for key, value in exact}
    left = total - sum(counts.values())
    ranked = sorted(
        ((value - int(value), -index, key) for index, (key, value) in enumerate(exact)),
        reverse=True,
    )
    for _, _, key in ranked[:left]:
        counts[key] += 1
    return [key for key, _ in weights for _ in range(counts[key])]


def weighted_nights(rng: random.Random, pairs: list[tuple[int, int]]) -> int:
    total = sum(weight for _, weight in pairs)
    roll = rng.randrange(total)
    cursor = 0
    for nights, weight in pairs:
        cursor += weight
        if roll < cursor:
            return nights
    return pairs[-1][0]


def sample_lead_days(rng: random.Random) -> int:
    roll = rng.randrange(1000)
    if roll < 124:
        return 0
    if roll < 364:
        return rng.randint(1, 7)
    if roll < 560:
        return rng.randint(8, 20)
    if roll < 780:
        return rng.randint(21, 60)
    if roll < 900:
        return rng.randint(61, 90)
    return rng.randint(91, 300)


def clean_name(value: str) -> str:
    text = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^A-Za-z '\-]", "", text)
    text = re.sub(r"\s+", " ", text).strip(" '-")
    return text or "Guest"


def stamp(day: date, hour: int, minute: int) -> datetime:
    return datetime(day.year, day.month, day.day, hour, minute, 0)


def fmt_money(cents: int | None) -> str:
    if cents is None:
        return ""
    return f"{cents // 100}.{cents % 100:02d}"


def fmt_date(value: date | None) -> str:
    if value is None:
        return ""
    return value.isoformat()


def fmt_ts(value: datetime) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S")


def write_csv(path: Path, header: list[str], rows: list[list[str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)


def load_properties() -> list[dict]:
    rows = list(csv.DictReader(PROPERTIES_TEXT.splitlines()))
    if len(rows) != 8:
        raise RuntimeError("properties must stay at 8 rows")
    return rows


def build_guests(rng: random.Random, fake: Faker) -> list[dict]:
    languages = allocate(LANGUAGE_WEIGHTS, N_GUESTS)
    countries = allocate(COUNTRY_WEIGHTS, N_GUESTS)
    degrees = (
        [0] * GUESTS_WITH_NO_RESERVATION
        + [1] * 5025
        + [2] * 1808
        + [3] * 485
        + [4]
        + [8]
        + [13] * 25
    )
    if len(degrees) != N_GUESTS or sum(degrees) != N_LINKS:
        raise RuntimeError("guest degree list does not match the link total")
    rng.shuffle(languages)
    rng.shuffle(countries)
    rng.shuffle(degrees)

    start = date(2021, 3, 1)
    end = date(2025, 6, 30)
    dob_start = date(1946, 1, 1)
    dob_end = date(2005, 12, 27)
    guests = []
    seen_names: set[tuple[str, str]] = set()
    for index in range(N_GUESTS):
        # Draw until the display name is unique. Shared names are not a planted issue.
        while True:
            first = clean_name(fake.first_name())
            last = clean_name(fake.last_name())
            if (first, last) not in seen_names:
                seen_names.add((first, last))
                break
        created_day = start + timedelta(days=rng.randrange((end - start).days + 1))
        created = stamp(created_day, rng.randint(8, 18), rng.randint(0, 59))
        updated = created + timedelta(days=rng.randint(0, 40))
        updated = stamp(updated.date(), rng.randint(8, 18), rng.randint(0, 59))
        if updated < created:
            updated = created
        dob = dob_start + timedelta(days=rng.randrange((dob_end - dob_start).days + 1))
        guests.append(
            {
                "guest_uuid": uid("guest", index),
                "first_name": first,
                "last_name": last,
                "date_of_birth": dob,
                "language_code": languages[index],
                "country_code": countries[index],
                "created_at": created,
                "updated_at": updated,
                "degree": degrees[index],
                "index": index,
            }
        )
    return guests


def build_contacts(rng: random.Random, guests: list[dict]) -> tuple[list[dict], list[dict]]:
    domains = ["example.com", "example.org", "example.net"]
    second_email = set(rng.sample(range(N_GUESTS), SECOND_EMAILS))
    second_phone = set(rng.sample(range(N_GUESTS), SECOND_PHONES))
    phone_numbers = rng.sample(range(10_000_000), N_PHONES)

    emails: list[dict] = []
    phones: list[dict] = []
    phone_cursor = 0
    email_cursor = 0
    for guest in guests:
        index = guest["index"]
        sequences = [1, 2] if index in second_email else [1]
        for sequence in sequences:
            local_first = re.sub(r"[^a-z]", "", guest["first_name"].lower()) or "guest"
            local_last = re.sub(r"[^a-z]", "", guest["last_name"].lower()) or "guest"
            domain = domains[(index + sequence - 1) % 3]
            created = guest["created_at"] + timedelta(days=sequence - 1)
            emails.append(
                {
                    "guest_email_uuid": uid("guest_email", email_cursor),
                    "guest_uuid": guest["guest_uuid"],
                    "email": f"{local_first}.{local_last}.{index}.{sequence}@{domain}",
                    "is_primary": sequence == 1,
                    "created_at": created,
                }
            )
            email_cursor += 1
        phone_sequences = [1, 2] if index in second_phone else [1]
        for sequence in phone_sequences:
            number = phone_numbers[phone_cursor]
            phone_cursor += 1
            phones.append(
                {
                    "guest_phone_uuid": uid("guest_phone", len(phones)),
                    "guest_uuid": guest["guest_uuid"],
                    "phone_number": f"+990555{number:07d}",
                    "raw_phone": f"+990 555 {number // 10000:03d} {number % 10000:04d}",
                    "is_primary": sequence == 1,
                    "created_at": guest["created_at"] + timedelta(days=sequence - 1),
                }
            )
    if len(emails) != N_EMAILS or len(phones) != N_PHONES:
        raise RuntimeError("contact row counts drifted")
    return emails, phones


def build_reservations(rng: random.Random, properties: list[dict]) -> list[dict]:
    months = allocate([(f"{year:04d}-{month:02d}", weight) for year, month, weight in MONTH_WEIGHTS], N_DISTINCT_RESERVATIONS)
    rooms = (
        ["Classic"] * 3996
        + ["Superior"] * 2997
        + ["Suite"] * 1998
        + ["Family"] * 999
    )
    parties = allocate([((1, 0), 65), ((2, 0), 25), ((3, 0), 5), ((1, 1), 5)], N_DISTINCT_RESERVATIONS)
    source_numbers = list(range(1, N_DISTINCT_RESERVATIONS + 1))
    property_order = properties[:]
    rng.shuffle(months)
    rng.shuffle(rooms)
    rng.shuffle(source_numbers)
    rng.shuffle(property_order)

    reservations = []
    for index in range(N_DISTINCT_RESERVATIONS):
        prop = property_order[index % len(property_order)]
        year, month = (int(part) for part in months[index].split("-"))
        last_day = calendar.monthrange(year, month)[1]
        if (year, month) == (2026, 12):
            last_day = 30
        arrival = date(year, month, rng.randint(1, last_day))
        night_weights = NIGHTS_BY_PROPERTY.get(prop["property_name"], NIGHTS_OTHER)
        nights = weighted_nights(rng, night_weights)
        max_nights = (LAST_DEPARTURE - arrival).days
        nights = max(1, min(nights, max_nights))
        departure = arrival + timedelta(days=nights)
        lead = sample_lead_days(rng)
        booked = arrival - timedelta(days=lead)
        if booked < date(2024, 7, 1):
            booked = date(2024, 7, 1)
            lead = (arrival - booked).days
        lag = rng.choice((0, 1, 1, 2, 2, 2, 3))
        created = stamp(booked + timedelta(days=lag), rng.randint(0, 23), rng.randint(0, 59))
        factor = rng.randint(85, 115)
        gross = (RATE_CENTS[rooms[index]] * nights * factor + 50) // 100
        ratio = NET_RATIO[prop["property_name"]]
        net = (gross * ratio + 50) // 100
        adults, children = parties[index]
        reservations.append(
            {
                "reservation_uuid": uid("reservation", index),
                "property_uuid": prop["property_uuid"],
                "property_name": prop["property_name"],
                "timezone": prop["timezone"],
                "status": "",
                "booked_on": booked,
                "arrival_date": arrival,
                "departure_date": departure,
                "adults": adults,
                "children": children,
                "gross_cents": gross,
                "net_cents": net,
                "room_type": rooms[index],
                "source_reservation_id": f"PMS-{source_numbers[index]:05d}",
                "created_at": created,
                "updated_at": created,
                "ratio": ratio,
                "version": "current",
            }
        )

    pick_order = list(range(N_DISTINCT_RESERVATIONS))
    rng.shuffle(pick_order)
    assign_status(reservations, pick_order)
    zero_status_amounts(reservations, pick_order)
    apply_date_issues(rng, reservations, pick_order)
    assign_updated_at(rng, reservations)
    apply_amount_issues_and_versions(reservations, pick_order)
    return reservations


def assign_status(reservations: list[dict], pick_order: list[int]) -> None:
    quotas = [
        ("checked_in", N_CHECKED_IN, lambda rec: rec["departure_date"] >= CHECKED_IN_DEPARTURE_FROM),
        ("cancelled", N_CANCELLED, lambda rec: True),
        ("no_show", N_NO_SHOW, lambda rec: True),
        ("tentative", N_TENTATIVE, lambda rec: True),
        ("optional", N_OPTIONAL, lambda rec: True),
        ("confirmed", N_CONFIRMED, lambda rec: True),
        ("checked_out", N_CHECKED_OUT, lambda rec: True),
    ]
    seen: set[int] = set()
    for status, count, predicate in quotas:
        got = 0
        for index in pick_order:
            if index in seen or not predicate(reservations[index]):
                continue
            reservations[index]["status"] = status
            seen.add(index)
            got += 1
            if got == count:
                break
        if got != count:
            raise RuntimeError(f"could not assign {count} {status} rows (got {got})")
    if len(seen) != N_DISTINCT_RESERVATIONS:
        raise RuntimeError("status assignment missed a reservation")


def zero_status_amounts(reservations: list[dict], pick_order: list[int]) -> None:
    cancelled = 0
    no_show = 0
    for index in pick_order:
        rec = reservations[index]
        if rec["status"] == "cancelled" and cancelled < N_CANCELLED_ZERO:
            rec["gross_cents"] = 0
            rec["net_cents"] = 0
            cancelled += 1
        elif rec["status"] == "no_show" and no_show < N_NO_SHOW_ZERO:
            rec["gross_cents"] = 0
            rec["net_cents"] = 0
            no_show += 1
    if cancelled != N_CANCELLED_ZERO or no_show != N_NO_SHOW_ZERO:
        raise RuntimeError("zero-amount status rows drifted")


def apply_date_issues(rng: random.Random, reservations: list[dict], pick_order: list[int]) -> None:
    used: set[int] = set()
    # Put these on stayed statuses. Question 4 drops other statuses by default.
    stayed = {"checked_out", "confirmed"}
    negative = []
    for index in pick_order:
        rec = reservations[index]
        arrival = rec["arrival_date"]
        if arrival.year == 2026 and arrival.month == 3 and rec["status"] in stayed:
            negative.append(index)
            if len(negative) == N_NEGATIVE_LEAD:
                break
    if len(negative) != N_NEGATIVE_LEAD:
        raise RuntimeError("March 2026 does not have enough stayed arrivals for negative lead times")
    used.update(negative)
    missing = []
    for index in pick_order:
        if index in used:
            continue
        if reservations[index]["status"] not in stayed and reservations[index]["status"] != "checked_in":
            continue
        missing.append(index)
        if len(missing) == N_NULL_BOOKED:
            break
    if len(missing) != N_NULL_BOOKED:
        raise RuntimeError("not enough stayed reservations for an empty booked_on")
    for index in negative:
        rec = reservations[index]
        extra = rng.randint(1, 14)
        booked = rec["arrival_date"] + timedelta(days=extra)
        lag = rng.choice((0, 1, 1, 2, 2, 2, 3))
        rec["booked_on"] = booked
        rec["created_at"] = stamp(booked + timedelta(days=lag), rng.randint(0, 23), rng.randint(0, 59))
        rec["negative_lead"] = True
    for index in missing:
        reservations[index]["booked_on"] = None
        reservations[index]["null_booked"] = True


def assign_updated_at(rng: random.Random, reservations: list[dict]) -> None:
    for rec in reservations:
        if rec["status"] == "checked_out":
            updated = stamp(rec["departure_date"], rng.randint(10, 20), rng.randint(0, 59))
        else:
            updated = rec["created_at"] + timedelta(days=rng.randint(0, 5))
            updated = stamp(updated.date(), rng.randint(8, 20), rng.randint(0, 59))
        if updated < rec["created_at"]:
            updated = rec["created_at"] + timedelta(hours=2)
        rec["updated_at"] = updated


def apply_amount_issues_and_versions(reservations: list[dict], pick_order: list[int]) -> None:
    blocked = {
        index
        for index, rec in enumerate(reservations)
        if rec.get("negative_lead") or rec.get("null_booked")
    }

    def eligible(index: int) -> bool:
        rec = reservations[index]
        return (
            index not in blocked
            and rec["status"] == "checked_out"
            and rec["booked_on"] is not None
            and rec["gross_cents"] not in (None, 0)
            and rec["net_cents"] is not None
            and SPEND_START <= rec["arrival_date"] <= SPEND_END
        )

    duplicates = []
    null_gross = []
    null_net = []
    for index in pick_order:
        if not eligible(index):
            continue
        if len(duplicates) < N_DUPLICATE_VERSIONS:
            duplicates.append(index)
        elif len(null_gross) < N_NULL_GROSS:
            null_gross.append(index)
        elif len(null_net) < N_NULL_NET:
            null_net.append(index)
        else:
            break
    if len(duplicates) != N_DUPLICATE_VERSIONS or len(null_gross) != N_NULL_GROSS or len(null_net) != N_NULL_NET:
        raise RuntimeError("could not place duplicate versions or empty amounts")

    for index in null_gross:
        reservations[index]["gross_cents"] = None
    for index in null_net:
        reservations[index]["net_cents"] = None

    clones = []
    for index in duplicates:
        current = reservations[index]
        old_updated = stamp(current["arrival_date"], 9, 0)
        if old_updated <= current["created_at"]:
            old_updated = current["created_at"] + timedelta(hours=1)
        if old_updated >= current["updated_at"]:
            current["updated_at"] = old_updated + timedelta(days=1)
        previous = dict(current)
        previous["gross_cents"] = current["gross_cents"] + 1500
        previous["net_cents"] = (previous["gross_cents"] * current["ratio"] + 50) // 100
        previous["updated_at"] = old_updated
        previous["version"] = "previous"
        clones.append(previous)
    reservations.extend(clones)


def slot_plan() -> list[tuple[tuple[bool, str], ...]]:
    empty: tuple[tuple[bool, str], ...] = ()
    two_primary = ((True, "primary_guest"), (True, "primary_guest"))
    no_primary_pair = ((False, "companion"), (False, "companion"))
    no_primary_four = tuple((False, "companion") for _ in range(4))
    booker = ((True, "primary_guest"), (False, "booker"))
    five = ((True, "primary_guest"),) + tuple((False, "companion") for _ in range(4))
    three = ((True, "primary_guest"),) + tuple((False, "companion") for _ in range(2))
    two = ((True, "primary_guest"), (False, "companion"))
    one = ((True, "primary_guest"),)
    plans = (
        [empty] * N_NO_LINK
        + [two_primary] * N_TWO_PRIMARY
        + [no_primary_pair] * N_NO_PRIMARY_PAIR
        + [no_primary_four] * N_NO_PRIMARY_FOUR
        + [booker] * N_BOOKER
        + [five] * N_FIVE_GUEST
        + [three] * N_THREE_GUEST
        + [two] * N_TWO_GUEST
    )
    singles = N_DISTINCT_RESERVATIONS - len(plans)
    plans.extend([one] * singles)
    if len(plans) != N_DISTINCT_RESERVATIONS:
        raise RuntimeError("link plans do not cover every reservation")
    if sum(len(plan) for plan in plans) != N_LINKS:
        raise RuntimeError("link plans do not match the guest degrees")
    return plans


def build_links(rng: random.Random, guests: list[dict], reservations: list[dict]) -> list[dict]:
    distinct = [rec for rec in reservations if rec["version"] == "current"]
    if len(distinct) != N_DISTINCT_RESERVATIONS:
        raise RuntimeError("distinct reservation count drifted")
    plans = slot_plan()
    rng.shuffle(plans)
    remaining = [guest["degree"] for guest in guests]
    active = [index for index, degree in enumerate(remaining) if degree > 0]
    position = {guest_index: slot for slot, guest_index in enumerate(active)}

    def deactivate(guest_index: int) -> None:
        slot = position.pop(guest_index)
        last = active[-1]
        active[slot] = last
        position[last] = slot
        active.pop()

    def take(count: int) -> list[int]:
        if len(active) < count:
            raise RuntimeError(f"need {count} guests with remaining stays, have {len(active)}")
        chosen_slots = rng.sample(range(len(active)), count)
        chosen = [active[slot] for slot in chosen_slots]
        for guest_index in chosen:
            remaining[guest_index] -= 1
            if remaining[guest_index] == 0:
                deactivate(guest_index)
        return chosen

    order = sorted(range(len(plans)), key=lambda index: (-len(plans[index]), index))
    links = []
    for plan_index in order:
        plan = plans[plan_index]
        if not plan:
            continue
        guest_indexes = take(len(plan))
        reservation = distinct[plan_index]
        for guest_index, (is_primary, role) in zip(guest_indexes, plan):
            links.append(
                {
                    "reservation_guest_uuid": uid("reservation_guest", len(links)),
                    "reservation_uuid": reservation["reservation_uuid"],
                    "guest_uuid": guests[guest_index]["guest_uuid"],
                    "is_primary": is_primary,
                    "role": role,
                    "created_at": reservation["created_at"],
                }
            )
    if len(links) != N_LINKS or any(remaining):
        raise RuntimeError("link assignment did not use every guest stay")
    return links


def reservation_rows(reservations: list[dict]) -> list[list[str]]:
    ordered = sorted(reservations, key=lambda rec: (rec["reservation_uuid"], rec["updated_at"], rec["version"]))
    rows = []
    for rec in ordered:
        rows.append(
            [
                rec["reservation_uuid"],
                rec["property_uuid"],
                rec["status"],
                fmt_date(rec["booked_on"]),
                fmt_date(rec["arrival_date"]),
                fmt_date(rec["departure_date"]),
                str(rec["adults"]),
                str(rec["children"]),
                "EUR",
                fmt_money(rec["gross_cents"]),
                fmt_money(rec["net_cents"]),
                rec["room_type"],
                rec["source_reservation_id"],
                fmt_ts(rec["created_at"]),
                fmt_ts(rec["updated_at"]),
            ]
        )
    return rows


def write_tables(data_dir: Path, guests, emails, phones, reservations, links) -> None:
    data_dir.mkdir(parents=True, exist_ok=True)
    (data_dir / "properties.csv").write_text(PROPERTIES_TEXT, encoding="utf-8")
    guest_rows = [
        [
            guest["guest_uuid"],
            guest["first_name"],
            guest["last_name"],
            fmt_date(guest["date_of_birth"]),
            guest["language_code"],
            guest["country_code"],
            fmt_ts(guest["created_at"]),
            fmt_ts(guest["updated_at"]),
        ]
        for guest in sorted(guests, key=lambda item: item["guest_uuid"])
    ]
    write_csv(
        data_dir / "guests.csv",
        ["guest_uuid", "first_name", "last_name", "date_of_birth", "language_code", "country_code", "created_at", "updated_at"],
        guest_rows,
    )
    write_csv(
        data_dir / "guest_emails.csv",
        ["guest_email_uuid", "guest_uuid", "email", "is_primary", "created_at"],
        [
            [row["guest_email_uuid"], row["guest_uuid"], row["email"], "true" if row["is_primary"] else "false", fmt_ts(row["created_at"])]
            for row in sorted(emails, key=lambda item: item["guest_email_uuid"])
        ],
    )
    write_csv(
        data_dir / "guest_phones.csv",
        ["guest_phone_uuid", "guest_uuid", "phone_number", "raw_phone", "is_primary", "created_at"],
        [
            [
                row["guest_phone_uuid"],
                row["guest_uuid"],
                row["phone_number"],
                row["raw_phone"],
                "true" if row["is_primary"] else "false",
                fmt_ts(row["created_at"]),
            ]
            for row in sorted(phones, key=lambda item: item["guest_phone_uuid"])
        ],
    )
    write_csv(
        data_dir / "reservations.csv",
        [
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
        reservation_rows(reservations),
    )
    write_csv(
        data_dir / "reservation_guests.csv",
        ["reservation_guest_uuid", "reservation_uuid", "guest_uuid", "is_primary", "role", "created_at"],
        [
            [
                row["reservation_guest_uuid"],
                row["reservation_uuid"],
                row["guest_uuid"],
                "true" if row["is_primary"] else "false",
                row["role"],
                fmt_ts(row["created_at"]),
            ]
            for row in sorted(links, key=lambda item: item["reservation_guest_uuid"])
        ],
    )


def write_zip(root: Path, data_dir: Path) -> None:
    readme = root / "README.md"
    if not readme.is_file():
        raise RuntimeError("README.md must exist before the zip is built")
    zip_path = data_dir / "bookboost_guest_data.zip"
    sources = {
        "README.md": readme,
        "properties.csv": data_dir / "properties.csv",
        "guests.csv": data_dir / "guests.csv",
        "guest_emails.csv": data_dir / "guest_emails.csv",
        "guest_phones.csv": data_dir / "guest_phones.csv",
        "reservations.csv": data_dir / "reservations.csv",
        "reservation_guests.csv": data_dir / "reservation_guests.csv",
    }
    with zipfile.ZipFile(zip_path, "w") as archive:
        for name in ZIP_NAMES:
            info = zipfile.ZipInfo(name, date_time=(2026, 11, 17, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            archive.writestr(info, sources[name].read_bytes())


def generate(root: Path = ROOT) -> None:
    rng = random.Random(SEED)
    fake = Faker("en_US")
    fake.seed_instance(SEED)
    properties = load_properties()
    guests = build_guests(rng, fake)
    emails, phones = build_contacts(rng, guests)
    reservations = build_reservations(rng, properties)
    links = build_links(rng, guests, reservations)
    data_dir = root / "data"
    write_tables(data_dir, guests, emails, phones, reservations, links)
    write_zip(root, data_dir)
    print(f"seed {SEED}")
    print(f"properties {len(properties)}")
    print(f"guests {len(guests)}")
    print(f"guest_emails {len(emails)}")
    print(f"guest_phones {len(phones)}")
    print(f"reservations {len(reservations)}")
    print(f"reservation_guests {len(links)}")


if __name__ == "__main__":
    generate()
