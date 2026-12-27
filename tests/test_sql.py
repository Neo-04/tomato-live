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

    # Legacy manual inserts overbooked this rider. Both must respect the
    # other reservation until one expires, then only one accept can win.
    assert accept(offers[0]) is None
    query("update offers set expires_at=now() where id=%s returning id", offers[1])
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


def ready():
    c, r = actor("customer"), actor("restaurant")
    oid = query("select place_order(%s,%s,500,28,77,'test')", c, r)["id"]
    query("select record_payment(%s,%s,500)", oid, oid)
    for s in ("ACCEPTED", "READY"):
        query("select set_status(%s,%s,%s)", r, oid, s)
    return oid


def claim():
    return query("select coalesce(jsonb_object_agg(order_id,token),'{}') from claim_dispatch(1000,30)")


def dispatch(oid, token, riders):
    return query("select dispatch_order(%s,%s,%s::uuid[],5,30)", oid, token, riders)


def pending(oid):
    return query("select id from offers where order_id=%s and status='PENDING'", oid)


def make_due(oid):
    query("update dispatch_jobs set run_after=now() where order_id=%s returning order_id", oid)


def test_lease_recovery_duplicate_dispatch_and_accept():
    oid, d = ready(), actor("rider")
    with ThreadPoolExecutor(4) as pool:
        claims = list(pool.map(lambda _: claim(), range(4)))
        tokens = [c[oid] for c in claims if oid in c]
        assert len(tokens) == 1
        make_due(oid)
        assert dispatch(oid, tokens[0], [d]) == "stale"
        token = claim()[oid]
        assert dispatch(oid, tokens[0], [d]) == "stale"
        outcomes = list(pool.map(lambda _: dispatch(oid, token, [d]), range(4)))
        assert sorted(outcomes) == ["offered", "stale", "stale", "stale"]
        f = pending(oid)

        def accept(_):
            try:
                return query("select accept_offer(%s,%s)", d, f)["order_id"]
            except psycopg.Error as exc:
                assert exc.sqlstate == "PT409"

        assert list(pool.map(accept, range(4))).count(oid) == 1
        assert query("select count(*) from dispatch_jobs where order_id=%s", oid) == 0


def test_capacity_reservation_and_delivery():
    d = actor("rider")
    ids = [ready(), ready()]
    tokens = claim()
    with ThreadPoolExecutor(2) as pool:
        outcomes = list(pool.map(lambda oid: dispatch(oid, tokens[oid], [d]), ids))
    assert sorted(outcomes) == ["offered", "retry"]
    winner, loser = [ids[outcomes.index(s)] for s in ("offered", "retry")]
    assert query("select rider_load(%s)", d) == 1
    query("select accept_offer(%s,%s)", d, pending(winner))
    assert query("select rider_load(%s)", d) == 1
    make_due(loser)
    assert dispatch(loser, claim()[loser], [d]) == "retry"
    for s in ("PICKED_UP", "DELIVERED"):
        query("select set_status(%s,%s,%s)", d, winner, s)
    assert query("select rider_load(%s)", d) == 0
    make_due(loser)
    assert dispatch(loser, claim()[loser], [d]) == "offered"


def test_timeout_next_rider_round_and_retry():
    oid = ready()
    ds = [actor("rider"), actor("rider")]
    assert dispatch(oid, claim()[oid], []) == "retry"
    assert oid not in claim()
    make_due(oid)
    for d in ds:
        assert dispatch(oid, claim()[oid], ds) == "offered"
        f = pending(oid)
        assert query("select rider_id from offers where id=%s", f) == d
        assert query("select abs(extract(epoch from expires_at-created_at)-30)<0.1 from offers where id=%s", f)
        query("update offers set expires_at=now() where id=%s returning id", f)
        with pytest.raises(psycopg.Error) as failure:
            query("select accept_offer(%s,%s)", d, f)
        assert failure.value.sqlstate == "PT409"
        assert query("select expire_offers(100)") >= 1
        assert query("select status from offers where id=%s", f) == "EXPIRED"
        assert query("select rider_load(%s)", d) == 0
    assert dispatch(oid, claim()[oid], ds) == "retry"
    assert query("select round_no from dispatch_jobs where order_id=%s", oid) == 2
    make_due(oid)
    assert dispatch(oid, claim()[oid], ds) == "offered"


@pytest.mark.parametrize("expired", [True, False])
def test_expiration_vs_acceptance(expired):
    oid, d = ready(), actor("rider")
    dispatch(oid, claim()[oid], [d])
    f = pending(oid)
    if expired:
        query("update offers set expires_at=now() where id=%s returning id", f)
    with ThreadPoolExecutor(2) as pool:
        sweep = pool.submit(query, "select expire_offers(100)")
        accept = pool.submit(query, "select accept_offer(%s,%s)", d, f)
        sweep.result()
        if expired:
            with pytest.raises(psycopg.Error) as failure:
                accept.result()
            assert failure.value.sqlstate == "PT409"
        else:
            assert accept.result()["order_id"] == oid
    query("select expire_offers(100)")
    status = query("select status from offers where id=%s", f)
    assert status == ("EXPIRED" if expired else "ACCEPTED")
    assert query("select count(*) from assignments where order_id=%s", oid) == int(not expired)


def test_duplicate_celery_delivery(monkeypatch):
    from unittest.mock import MagicMock

    from app.services import dispatch_service
    from app.workers.dispatch_tasks import match_order

    oid, d = ready(), actor("rider")
    job = dict(order_id=oid, token=claim()[oid], lat=28, lng=77)
    client = MagicMock()
    outcomes = []

    def execute(name, params):
        assert name == "dispatch_order"
        result = query(
            "select dispatch_order(%s,%s,%s::uuid[],%s,%s)",
            params["oid"], params["token"], params["candidates"],
            params["retry_seconds"], params["timeout_seconds"],
        )
        outcomes.append(result)
        response = MagicMock()
        response.execute.return_value.data = result
        return response

    client.rpc.side_effect = execute
    monkeypatch.setattr(dispatch_service, "db", lambda: client)
    monkeypatch.setattr(dispatch_service, "nearest_online", lambda *_: [str(d)])
    for _ in range(2):
        match_order.apply(args=[job], throw=True)
    assert outcomes == ["offered", "stale"]
    assert query("select count(*) from offers where order_id=%s", oid) == 1


def test_dispatch_grants():
    for role in ("anon", "authenticated", "service_role"):
        assert query(
            """select count(*) from pg_proc where pronamespace='public'::regnamespace
               and proname in ('dispatch_order','claim_dispatch','expire_offers',
                               'rider_load','accept_offer')
               and has_function_privilege(%s,oid,'execute')""", role
        ) == (5 if role == "service_role" else 0)
