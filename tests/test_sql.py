"""Run against a disposable PostgreSQL database AFTER the migration."""

import os
from concurrent.futures import ThreadPoolExecutor

import pytest

if not os.getenv("TEST_DATABASE_URL"):
    pytest.skip("Set TEST_DATABASE_URL", allow_module_level=True)
import psycopg


def query(sql, *args):
    with psycopg.connect(os.environ["TEST_DATABASE_URL"]) as conn:
        return conn.execute(sql, args).fetchone()[0]


def actor(role):
    return query(
        "insert into actors(role,is_eval,lat,lng,capacity) values(%s,true,28,77,%s) returning id",
        role,
        1 if role == "rider" else None,
    )


def test_order_races():
    c, r, d = [actor(role) for role in ("customer", "restaurant", "rider")]

    def place(k):
        return query("select place_order(%s,%s,500,28,77,%s)", c, r, k)["id"]

    with ThreadPoolExecutor(4) as pool:
        ids = list(pool.map(place, ["one"] * 4))
    assert len(set(ids)) == 1
    offers = []
    for oid in (ids[0], place("two")):
        with pytest.raises(psycopg.Error, match="Transition unavailable"):
            query("select set_status(%s,%s,'ACCEPTED')", r, oid)
        query("select record_payment(%s,%s,500)", oid, oid)
        with pytest.raises(psycopg.Error, match="repeated"):
            query("select record_payment(%s,%s,500)", oid, oid)
        for s in ("ACCEPTED", "READY"):
            query("select set_status(%s,%s,%s)", r, oid, s)
        offers.append(
            query(
                "insert into offers(order_id,rider_id) values(%s,%s) returning id",
                oid,
                d,
            )
        )

    def accept(f):
        try:
            return query("select accept_offer(%s,%s)", d, f)["order_id"]
        except psycopg.Error as e:
            assert e.sqlstate == "PT409"

    with ThreadPoolExecutor(4) as pool:
        winners = list(filter(None, pool.map(accept, offers * 2)))
    assert len(winners) == 1
    for s in ("PICKED_UP", "DELIVERED"):
        query("select set_status(%s,%s,%s)", d, winners[0], s)
    old = query(
        "update offers set expires_at=now()-interval '1 second' where rider_id=%s and status='PENDING' returning id",
        d,
    )
    assert accept(old) is None
