"""Share links open the same read-only dashboard the signed-in owner sees."""

import re
from datetime import UTC, datetime, timedelta

import pytest

from app.main import create_app
from app.models import normalize_reading
from tests.conftest import client_for, make_user
from tests.conftest import test_settings as make_settings

TOKEN = "test-share-token-123456"
USED = re.compile(r"window\.(owlet\w+)\(")
SHARE_PAGES = ("", "/data", "/night", "/rhythms")
SHARE_GET_APIS = (
    "/api/health",
    "/api/accounts",
    "/api/history-settings",
    "/api/devices",
    "/api/device-info",
    "/api/readings?hours=24",
    "/api/readings/window?around=2026-07-02T01:30:00Z&span=45",
    "/api/oxygen-dips/window?around=2026-07-02T01:30:00Z&span=45",
    "/api/summary?hours=24",
    "/api/insights?hours=24",
    "/api/rollups?bucket=hour&hours=24",
    "/api/notifications?hours=24",
    "/api/oxygen-challenges?hours=24",
    "/api/events?hours=48",
    "/api/widget?hours=24",
    "/api/reports/oxygen-dips.pdf",
    "/api/reports/oxygen-dips.pdf?date=today",
)
WRITE_PATHS = (
    ("POST", "/api/events"),
    ("DELETE", "/api/events/1"),
    ("POST", "/api/oxygen-challenges"),
    ("PATCH", "/api/oxygen-challenges/1"),
    ("DELETE", "/api/oxygen-challenges/1"),
    ("POST", "/api/notifications/read"),
    ("PATCH", "/api/accounts/1"),
    ("POST", "/api/push/subscribe"),
    ("GET", "/api/export/readings.csv"),
    ("GET", "/api/me"),
)


def _missing(html):
    return {name for name in USED.findall(html) if f"window.{name} = " not in html}


async def _seed_reading(store, account_id, timestamp, *, hr=120, spo2=98, device="AC123"):
    await store.insert_reading(
        normalize_reading(
            {
                "heart_rate": hr,
                "oxygen_saturation": spo2,
                "last_updated": timestamp,
                "movement": 12,
            },
            device,
        ),
        account_id=account_id,
    )


@pytest.mark.asyncio
async def test_the_share_page_defines_every_shared_helper_it_calls(app_bundle):
    _app, store, auth_store = app_bundle
    _user, session = await make_user(auth_store, "parent@example.test")
    app = create_app(
        store=store, settings=make_settings(owlet_share_token=TOKEN), start_poller=False, auth_store=auth_store
    )
    shared = client_for(app).get(f"/share/{TOKEN}").text
    assert "owletO2" in USED.findall(shared)
    assert _missing(shared) == set()
    for path in ("/", "/data", "/night", "/rhythms"):
        assert _missing(client_for(app, session).get(path).text) == set()
    for suffix in SHARE_PAGES:
        assert _missing(client_for(app).get(f"/share/{TOKEN}{suffix}").text) == set()


@pytest.mark.asyncio
async def test_share_now_page_matches_signed_in_shell_and_stays_prefixed(app_bundle):
    _app, store, auth_store = app_bundle
    await store.init()
    user, session = await make_user(auth_store, "parent@example.test")
    await store.create_account(email="sock@example.test", user_id=user["id"])
    app = create_app(
        store=store, settings=make_settings(owlet_share_token=TOKEN), start_poller=False, auth_store=auth_store
    )
    signed_in = client_for(app, session).get("/").text
    shared = client_for(app).get(f"/share/{TOKEN}").text

    assert "status-line" in signed_in and "status-line" in shared
    assert 'class="shell-tabs"' in shared
    assert 'class="shell-bottom"' in shared
    assert f'href="/share/{TOKEN}"' in shared
    assert f'href="/share/{TOKEN}/night"' in shared
    assert f'href="/share/{TOKEN}/rhythms"' in shared
    assert f'href="/share/{TOKEN}/data"' in shared
    assert "window.OWLET_SHARE_MODE = true" in shared
    assert f'window.OWLET_SHARE_BASE = "/share/{TOKEN}"' in shared
    assert "body.share-mode #openSettings" in shared
    assert 'id="openSettings"' in shared
    assert "if (!window.OWLET_SHARE_MODE) window.location.href = '/login'" in shared


@pytest.mark.asyncio
async def test_share_subpages_and_read_only_apis_work_without_login(app_bundle):
    _app, store, auth_store = app_bundle
    await store.init()
    user, _session = await make_user(auth_store, "parent@example.test")
    account = await store.create_account(email="sock@example.test", user_id=user["id"])
    stamp = datetime.now(UTC).replace(microsecond=0) - timedelta(minutes=5)
    await _seed_reading(store, int(account["id"]), stamp.isoformat().replace("+00:00", "Z"))
    app = create_app(
        store=store, settings=make_settings(owlet_share_token=TOKEN), start_poller=False, auth_store=auth_store
    )
    client = client_for(app)

    now_page = client.get(f"/share/{TOKEN}")
    assert now_page.status_code == 200
    assert "Today" in now_page.text
    for suffix, marker in (("/data", "V1 data workbench"), ("/night", "Tonight"), ("/rhythms", "Rhythms")):
        page = client.get(f"/share/{TOKEN}{suffix}")
        assert page.status_code == 200, suffix
        assert marker in page.text
        assert f"/share/{TOKEN}" in page.text
        assert page.headers.get("location") is None

    for path in SHARE_GET_APIS:
        response = client.get(f"/share/{TOKEN}{path}")
        assert response.status_code == 200, path
        if path.endswith(".pdf") or ".pdf?" in path:
            assert response.headers["content-type"].startswith("application/pdf")
            assert response.content.startswith(b"%PDF")
        elif path.startswith("/api/readings?"):
            payload = response.json()
            assert payload[0]["heart_rate"] == 120

    accounts = client.get(f"/share/{TOKEN}/api/accounts").json()["accounts"]
    assert accounts and "dashboard_preferences" in accounts[0]
    assert "refresh_token" not in accounts[0]
    assert "owlet_password" not in accounts[0]


@pytest.mark.asyncio
async def test_share_rejects_invalid_tokens_and_write_endpoints(app_bundle):
    _app, store, auth_store = app_bundle
    app = create_app(
        store=store, settings=make_settings(owlet_share_token=TOKEN), start_poller=False, auth_store=auth_store
    )
    client = client_for(app)
    assert client.get("/share/wrong-token-with-enough-length").status_code == 404
    assert client.get("/share/wrong-token-with-enough-length/night").status_code == 404
    assert client.get("/share/wrong-token-with-enough-length/api/events").status_code == 404
    assert client.get(f"/share/{TOKEN}").status_code == 200

    for method, path in WRITE_PATHS:
        response = client.request(method, f"/share/{TOKEN}{path}", json={"kind": "Feeding"})
        assert response.status_code in {404, 405}, (method, path, response.status_code)

    anonymous_home = client.get("/", follow_redirects=False)
    assert anonymous_home.status_code == 303
    assert anonymous_home.headers["location"] == "/login"


@pytest.mark.asyncio
async def test_share_queries_prefer_the_active_account_over_a_disconnected_one(app_bundle):
    _app, store, auth_store = app_bundle
    await store.init()
    user, session = await make_user(auth_store, "parent@example.test")
    stale = await store.create_account(email="old@example.test", user_id=user["id"])
    active = await store.create_account(email="live@example.test", user_id=user["id"])
    stamp = "2026-07-02T01:00:00Z"
    await _seed_reading(store, int(stale["id"]), stamp, hr=90, spo2=91)
    await _seed_reading(store, int(active["id"]), stamp, hr=130, spo2=98)
    await store.disconnect_account(int(stale["id"]), user_id=user["id"])

    app = create_app(
        store=store, settings=make_settings(owlet_share_token=TOKEN), start_poller=False, auth_store=auth_store
    )
    signed_in = client_for(app, session)
    shared = client_for(app)

    owner_readings = signed_in.get(f"/api/readings?hours=24&account={active['id']}").json()
    share_readings = shared.get(f"/share/{TOKEN}/api/readings?hours=24").json()
    share_scoped = shared.get(f"/share/{TOKEN}/api/readings?hours=24&account={active['id']}").json()
    share_accounts = shared.get(f"/share/{TOKEN}/api/accounts").json()["accounts"]

    assert [row["heart_rate"] for row in owner_readings] == [130]
    assert [row["heart_rate"] for row in share_readings] == [130]
    assert [row["heart_rate"] for row in share_scoped] == [130]
    assert {account["id"] for account in share_accounts} == {active["id"]}
    assert shared.get(f"/share/{TOKEN}/api/readings?account={stale['id']}").status_code == 404
