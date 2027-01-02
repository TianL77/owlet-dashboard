from __future__ import annotations

import asyncio
import csv
import io
import json
import logging
import secrets
import time
from contextlib import asynccontextmanager, suppress
from datetime import date, datetime, timedelta, timezone
from pathlib import Path as FilePath
from typing import Literal
from urllib.parse import urlsplit

from fastapi import Body, Depends, FastAPI, Form, HTTPException, Path, Query, Request
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)

from app import auth_pages
from app.analytics import (
    O2_THRESHOLD_MAX,
    O2_THRESHOLD_MIN,
    build_insights,
    build_rollups,
    relabel_rollups,
    resolve_o2_thresholds,
)
from app.auth_routes import SESSION_COOKIE, current_user, require_user
from app.auth_routes import router as auth_router
from app.auth_store import AuthStore
from app.config import (
    BROWSER_TIMEZONE_PREF,
    Settings,
    display_timezone,
    zoneinfo_from_name,
)
from app.dashboard import render_dashboard
from app.demo import DESKTOP_ORIGIN, DesktopSampleHost
from app.dip_notes import (
    CARE_EVENT_DIP_NOTE_KIND,
    DIP_NOTE_COOLDOWN_MAX_SECONDS,
    DIP_NOTE_COOLDOWN_MIN_SECONDS,
    DIP_NOTE_MIN_DURATION_MAX_SECONDS,
    DIP_NOTE_MIN_DURATION_MIN_SECONDS,
    NOTE_MATCH_TOLERANCE_SECONDS,
    NOTE_MAX_CHARS,
    attach_notes_to_dip_dicts,
    parse_dip_note_text,
    sanitize_dip_note_snapshot,
)
from app.feed_units import (
    parse_feed_amount_ml,
    parse_feed_note,
    parse_thickener_ml,
    parse_thickener_name,
)
from app.feed_window import (
    FEED_CONTEXT_LOOKBACK_MINUTES,
    feed_context_reading_bounds,
    normalize_feed_write,
    parse_feed_duration_min,
    parse_feed_time,
    relabel_feed_events,
)
from app.mini_page import mini_page
from app.night_page import render_night_page
from app.now_page import render_now_page
from app.owlet_client import OwletClient
from app.owlet_errors import link_error
from app.owlet_profiles import BABY_FIELDS, effective_preferences, fetch_profiles, save_profiles, sync_profiles
from app.oxygen_dip_report import pdf_filename, render_oxygen_dip_pdf
from app.oxygen_dip_weekly import resolve_weekly_range
from app.oxygen_dip_weekly_report import render_weekly_oxygen_pdf, weekly_pdf_filename
from app.oxygen_dips import (
    CARE_EVENT_FEED_KIND,
    DAY_CONTEXT_PADDING,
    EXTRACTION_END_SLACK,
    FEED_CYCLE_WINDOW_MINUTES,
    MIN_DURATION_SECONDS_MAX,
    MOVEMENT_ARTIFACT_THRESHOLD,
    TODAY_DATE_TOKEN,
    build_dip_report,
    dip_trace_samples,
    dips_overlapping_window,
    find_raw_oxygen_dips,
    group_dips_into_events,
    local_day_bounds,
    movement_source_from_prefs,
    resolve_report_timezone,
)
from app.poller import Poller, create_account_poller, create_owlet_poller, history_for_client
from app.push import PushService, is_allowed_endpoint
from app.push_store import (
    PUSH_ALL_CATEGORIES, PUSH_BASE_POWER, PUSH_BATTERY, PUSH_DIP_NOTE, PUSH_MONITORING, PUSH_OXYGEN, PushStore,
)
from app.pwa import MANIFEST, SERVICE_WORKER_JS
from app.quality import is_offline_reading
from app.ratelimit import RateLimiter
from app.rhythm_rollups import BUCKETS as RHYTHM_BUCKETS
from app.rhythm_rollups import RhythmRollups
from app.rhythms_page import render_rhythms_page
from app.security import hash_password, hash_token
from app.share import DISCONNECTED_ACCOUNT_STATUS, SHARE_TOKEN_MIN_LENGTH, share_base_path
from app.store import ReadingStore

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)
STATIC_DIR = FilePath(__file__).parent / "static"
JSON_BODY = Body(default_factory=dict)


def _app_version() -> str:
    """Installed package version, for the health check / UI version badge.

    The container installs the package (``pip install .``), so this reflects the
    running build. In the frozen desktop sidecar the metadata may be absent —
    that's fine, the desktop shell injects its own (authoritative) version.
    """
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version("owlet-dashboard")
    except PackageNotFoundError:
        return "dev"


def _desktop_config_path(settings: Settings) -> FilePath:
    return FilePath(settings.database_path).parent / "desktop-config.json"


def _read_desktop_config(settings: Settings) -> dict[str, object]:
    try:
        return json.loads(_desktop_config_path(settings).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_desktop_config(settings: Settings, data: dict[str, object]) -> None:
    path = _desktop_config_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


async def _probe_owlet_instance(url: str) -> bool:
    """Confirm a URL is a reachable Owlet Dashboard before we point the window
    at it. Server-side (no browser CORS) via stdlib, off the event loop."""
    import urllib.request

    def _get() -> bool:
        req = urllib.request.Request(
            url.rstrip("/") + "/api/health", headers={"User-Agent": "owlet-desktop"}
        )
        with urllib.request.urlopen(req, timeout=6) as resp:  # noqa: S310 - user-entered URL
            return bool(json.loads(resp.read().decode("utf-8")).get("ok"))

    try:
        return await asyncio.to_thread(_get)
    except Exception:
        return False


def _reading_response(row, *, include_raw: bool = False) -> dict[str, object]:
    """Serialize a reading for dashboard use, zeroing stale no-signal vitals.

    Owlet can hold the last HR/O₂ values while explicitly reporting sock disconnect/off.
    Keep the raw payload unchanged for debugging, but make graph/table points read as zero
    so the no-signal segment does not look like valid physiological data.
    """

    payload = row.model_dump(mode="json", exclude=None if include_raw else {"raw"})
    if is_offline_reading(row):
        payload["heart_rate"] = 0
        payload["oxygen_saturation"] = 0
        payload["movement"] = 0
        payload["movement_bucket"] = 0
        payload["oxygen_10_av"] = 0
    source = row.raw.get("source") if isinstance(getattr(row, "raw", None), dict) else None
    if isinstance(source, str) and source:
        payload["source"] = source
    return payload


# Same columns, in the same order, as the Data page's own "CSV" button.
EXPORT_COLUMNS = (
    "recorded_at",
    "device_serial",
    "heart_rate",
    "oxygen_saturation",
    "movement",
    "sleep_state",
    "battery",
    "skin_temperature",
)


def _export_time(value: str | None, name: str) -> datetime | None:
    """An ISO 8601 query value as a UTC datetime; no offset means UTC. Stored
    timestamps are UTC text, so the bound has to be UTC to compare correctly."""
    if not value:
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return moment.astimezone(timezone.utc) if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
    except (ValueError, OverflowError):
        raise HTTPException(status_code=400, detail=f"{name} must be an ISO 8601 timestamp") from None


def _csv_cell(value: object) -> object:
    # Treat formula-like strings as text when opened in a spreadsheet.
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    # 97.0 -> 97, as the browser's own CSV writes it; missing values stay empty.
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return "" if value is None else value


def _csv_lines(rows: list[list[object]]) -> str:
    buffer = io.StringIO()
    csv.writer(buffer, lineterminator="\n").writerows(rows)
    return buffer.getvalue()


def _payload_feed_start(payload: dict[str, object], fallback: datetime | str | None) -> datetime:
    raw = payload.get("at")
    if isinstance(raw, str) and raw.strip():
        moment = parse_feed_time(raw)
        if moment is None:
            raise ValueError("Invalid timestamp")
        return moment
    if fallback is None:
        return datetime.now(timezone.utc)
    moment = parse_feed_time(fallback)
    if moment is None:
        raise ValueError("Invalid timestamp")
    return moment


def _payload_feed_end(payload: dict[str, object]) -> tuple[bool, datetime | None]:
    if "ends_at" not in payload:
        return False, None
    raw = payload.get("ends_at")
    if raw in (None, ""):
        return True, None
    if not isinstance(raw, str):
        raise ValueError("Invalid timestamp")
    moment = parse_feed_time(raw)
    if moment is None:
        raise ValueError("Invalid timestamp")
    return True, moment


def _normalized_feed_times(
    *,
    start_at: datetime,
    ends_at: datetime | None,
    duration_min: object,
) -> tuple[datetime | None, float | None]:
    parsed_duration = parse_feed_duration_min(duration_min)
    if parsed_duration is None and isinstance(duration_min, (int, float)) and not isinstance(duration_min, bool):
        # Keep the historical create path: junk durations are dropped, not stored.
        parsed_duration = None
    return normalize_feed_write(
        start_at=start_at,
        ends_at=ends_at,
        duration_min=parsed_duration,
    )


def _care_event_note_from_payload(kind: str, value: object) -> str:
    """Keep the stored note intact. Over-limit notes are rejected, never clipped."""
    if kind == CARE_EVENT_FEED_KIND:
        return parse_feed_note(value)
    if kind == CARE_EVENT_DIP_NOTE_KIND:
        return parse_dip_note_text(value)
    text = "" if value is None else str(value)
    if len(text) > NOTE_MAX_CHARS:
        raise ValueError(f"note is too long (max {NOTE_MAX_CHARS} characters)")
    return text


def create_app(
    store: ReadingStore | None = None,
    settings: Settings | None = None,
    start_poller: bool = True,
    auth_store: AuthStore | None = None,
    push: PushService | None = None,
    desktop_sample: DesktopSampleHost | None = None,
) -> FastAPI:
    settings = settings or Settings()
    store = store or ReadingStore(settings.database_path)
    auth_store = auth_store or AuthStore(settings.database_path)
    push = push or PushService.from_settings(settings, PushStore(store.db_path))
    if push.interruption_active is None:
        push.interruption_active = store.monitoring_interruption_active
    state: dict[str, object] = {"store": store}
    rollup_cache: dict[tuple, tuple[float, dict]] = {}
    rhythm_rollups = RhythmRollups(store)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await store.init()
        await auth_store.init()
        await push.store.init()
        if settings.seed_default_admin and await auth_store.get_user_by_email("admin") is None:
            await auth_store.create_user("admin", hash_password("password"))
            logger.warning(
                "Seeded default login admin/password (SEED_DEFAULT_ADMIN=true). "
                "Do NOT expose this instance publicly with this flag on."
            )
        pollers: list[Poller] = []
        clients: list[OwletClient] = []
        # When the desktop app is pointed at a remote server it's a pure viewer —
        # a local collector here would just fight the remote for the Owlet token.
        remote_mode = bool(settings.desktop_mode and _read_desktop_config(settings).get("backend"))
        if start_poller and not remote_mode:
            accounts = await store.list_accounts()
            token_accounts = [
                account
                for account in accounts
                if (account.get("refresh_token") and account.get("status") == "active")
                or account.get("owlet_password")
            ]
            if token_accounts:
                for account in token_accounts:
                    try:
                        poller, client = await create_account_poller(
                            store=store,
                            account=account,
                            interval_seconds=int(
                                account.get("poll_interval_seconds") or settings.poll_interval_seconds
                            ),
                            password=account.get("owlet_password"),
                            history_days=settings.history_days,
                            history_interval_seconds=settings.history_interval_seconds,
                            event_sink=push.enqueue,
                        )
                        poller.start()
                        pollers.append(poller)
                        clients.append(client)
                    except Exception:
                        logger.exception("Could not start Owlet poller for account_id=%s", account.get("id"))
                        await store.update_account_status(int(account["id"]), "needs_reauth")
            elif settings.has_owlet_credentials:
                try:
                    accounts_list = await store.list_accounts()
                    default_account_id = (
                        int(accounts_list[0]["id"])
                        if accounts_list
                        else int((await store.create_account(email=settings.owlet_email or ""))["id"])
                    )
                    await store.update_account_profile(
                        default_account_id,
                        email=settings.owlet_email or "",
                        region=settings.owlet_region,
                        display_name=settings.owlet_email or "Owlet account",
                    )
                    poller, client = await create_owlet_poller(
                        store=store,
                        email=settings.owlet_email or "",
                        password=settings.owlet_password or "",
                        region=settings.owlet_region,
                        interval_seconds=settings.poll_interval_seconds,
                        account_id=default_account_id,
                        history_days=settings.history_days,
                        history_interval_seconds=settings.history_interval_seconds,
                        event_sink=push.enqueue,
                    )
                    poller.start()
                    pollers.append(poller)
                    clients.append(client)
                except Exception:
                    logger.exception("Could not start Owlet poller")
            else:
                logger.warning("No Owlet token account or OWLET_EMAIL/OWLET_PASSWORD set; dashboard will show stored data only")
            if pollers:
                state["pollers"] = pollers
                state["clients"] = clients
        rollup_task = asyncio.create_task(rhythm_rollups.run()) if start_poller and not remote_mode else None
        # Sending runs in its own task so a slow push service never touches polling.
        push_task = asyncio.create_task(push.run(), name="owlet-web-push") if push.available else None
        try:
            yield
        finally:
            if push_task is not None:
                push_task.cancel()
                with suppress(asyncio.CancelledError):
                    await push_task
            if desktop_sample is not None:
                await desktop_sample.close()
            if rollup_task is not None:
                rollup_task.cancel()
                with suppress(asyncio.CancelledError):
                    await rollup_task
            for poller in pollers:
                await poller.stop()
            for client in clients:
                await client.close()

    app = FastAPI(title="Owlet History Server", lifespan=lifespan)
    app.state.owlet_state = state
    app.state.settings = settings
    app.state.auth_store = auth_store
    app.state.rate_limiter = RateLimiter()
    app.state.push = push
    app.include_router(auth_router)

    @app.middleware("http")
    async def share_guard(request: Request, call_next):
        if request.url.path.startswith("/share/"):
            if _share_path_is_authorized(request.url.path, settings.owlet_share_token):
                return await call_next(request)
            return Response(status_code=404)
        return await call_next(request)

    @app.get("/")
    async def home(request: Request):
        if settings.desktop_mode:
            cfg = _read_desktop_config(settings)
            if cfg.get("backend"):
                return HTMLResponse(auth_pages.desktop_redirect_page(str(cfg["backend"])))
            if cfg.get("mode") != "local":  # first run — offer the launcher
                return HTMLResponse(auth_pages.desktop_launcher_page(show_sample=desktop_sample is not None))
        user = await current_user(request)
        if user is None:
            return RedirectResponse("/login", status_code=303)
        accounts = await store.list_accounts(user_id=user["id"])
        # A logged-out ("disconnected") account keeps its data but doesn't count
        # as linked — fall through to onboarding so the user can sign back in.
        if not any(a.get("status") != "disconnected" for a in accounts):
            return HTMLResponse(auth_pages.onboarding_page(
                desktop_mode=settings.desktop_mode, show_sample=desktop_sample is not None,
            ))
        return HTMLResponse(render_now_page())

    @app.get("/desktop")
    async def desktop_launcher(request: Request):
        if not settings.desktop_mode:
            return RedirectResponse("/", status_code=303)
        cfg = _read_desktop_config(settings)
        backend = cfg.get("backend")
        return HTMLResponse(
            auth_pages.desktop_launcher_page(
                current_backend=str(backend) if backend else None, show_sample=desktop_sample is not None,
            )
        )

    @app.post("/desktop/sample", include_in_schema=False)
    async def desktop_try_sample(request: Request):
        if desktop_sample is None or not settings.desktop_mode:
            raise HTTPException(status_code=404, detail="Not found")
        if (request.headers.get("host") != "127.0.0.1:8877"
                or request.headers.get("origin") != DESKTOP_ORIGIN
                or not request.client or request.client.host != "127.0.0.1"):
            raise HTTPException(status_code=403, detail="Sample mode is local only")
        try:
            return RedirectResponse(await desktop_sample.open(), status_code=303)
        except (OSError, RuntimeError):
            logger.exception("Sample dashboard unavailable")
            return HTMLResponse(auth_pages.desktop_launcher_page(
                error="Could not start sample mode. Port 8878 may be in use.",
                show_sample=True,
            ), status_code=503)

    @app.post("/desktop/use-local")
    async def desktop_use_local():
        if not settings.desktop_mode:
            raise HTTPException(status_code=404, detail="Not found")
        _write_desktop_config(settings, {"mode": "local"})
        return RedirectResponse("/", status_code=303)

    @app.post("/desktop/reset")
    async def desktop_reset():
        """Clear the local/remote choice so the app returns to the launcher —
        used on logout, so signing out lands on the 'how do you want to use
        this app?' chooser rather than straight back on the local link page."""
        if not settings.desktop_mode:
            raise HTTPException(status_code=404, detail="Not found")
        _write_desktop_config(settings, {})
        return {"ok": True}

    @app.post("/desktop/connect")
    async def desktop_connect(payload: dict[str, object] = JSON_BODY):
        if not settings.desktop_mode:
            raise HTTPException(status_code=404, detail="Not found")
        url = str(payload.get("url") or "").strip().rstrip("/")
        if not url.startswith(("http://", "https://")):
            raise HTTPException(status_code=400, detail="Enter a full http:// or https:// address")
        if not await _probe_owlet_instance(url):
            raise HTTPException(
                status_code=400, detail="Couldn't reach an Owlet Dashboard at that address"
            )
        _write_desktop_config(settings, {"mode": "remote", "backend": url})
        return {"ok": True, "url": url}

    @app.get("/data")
    async def data_workbench(request: Request):
        user = await current_user(request)
        if user is None:
            return RedirectResponse("/login", status_code=303)
        accounts = await store.list_accounts(user_id=user["id"])
        if not any(a.get("status") != "disconnected" for a in accounts):
            return RedirectResponse("/", status_code=303)
        return HTMLResponse(render_dashboard())

    @app.get("/night")
    async def night_report(request: Request):
        user = await current_user(request)
        if user is None:
            return RedirectResponse("/login", status_code=303)
        return HTMLResponse(render_night_page())

    @app.get("/rhythms")
    async def rhythms_report(request: Request):
        user = await current_user(request)
        if user is None:
            return RedirectResponse("/login", status_code=303)
        return HTMLResponse(render_rhythms_page())

    @app.get("/manifest.webmanifest")
    async def manifest() -> Response:
        return Response(
            json.dumps(MANIFEST),
            media_type="application/manifest+json",
            headers={"Cache-Control": "public, max-age=3600"},
        )

    @app.get("/sw.js")
    async def service_worker() -> Response:
        return Response(
            SERVICE_WORKER_JS,
            media_type="application/javascript",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/icon-{size}.png")
    async def icon(size: Literal["32", "180", "192", "512"]) -> FileResponse:
        return FileResponse(
            STATIC_DIR / f"icon-{size}.png",
            media_type="image/png",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    @app.get("/favicon.ico")
    async def favicon() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "favicon.ico",
            media_type="image/x-icon",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    @app.get("/theme.css")
    async def theme_css() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "theme.css",
            media_type="text/css",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/insights.js")
    async def insights_js() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "insights.js",
            media_type="application/javascript",
            headers={"Cache-Control": "no-cache"},
        )

    @app.get("/logo.svg")
    async def logo() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "logo.svg",
            media_type="image/svg+xml",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    @app.get("/preview-today.png")
    async def preview_today() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "preview-today.png",
            media_type="image/png",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    @app.get("/share/{token}", response_class=HTMLResponse)
    async def shared_now(token: str = Path(min_length=SHARE_TOKEN_MIN_LENGTH)) -> str:
        _require_share_token(token, settings)
        return render_now_page(share_mode=True, share_base=share_base_path(token))

    @app.get("/share/{token}/data", response_class=HTMLResponse)
    async def shared_dashboard(token: str = Path(min_length=SHARE_TOKEN_MIN_LENGTH)) -> str:
        _require_share_token(token, settings)
        return render_dashboard(api_base=share_base_path(token), share_mode=True)

    @app.get("/share/{token}/night", response_class=HTMLResponse)
    async def shared_night(token: str = Path(min_length=SHARE_TOKEN_MIN_LENGTH)) -> str:
        _require_share_token(token, settings)
        return render_night_page(share_mode=True, share_base=share_base_path(token))

    @app.get("/share/{token}/rhythms", response_class=HTMLResponse)
    async def shared_rhythms(token: str = Path(min_length=SHARE_TOKEN_MIN_LENGTH)) -> str:
        _require_share_token(token, settings)
        return render_rhythms_page(share_mode=True, share_base=share_base_path(token))

    @app.get("/api/health")
    async def health() -> dict[str, object]:
        return {
            "ok": True,
            "collecting": bool(state.get("pollers")),
            "has_credentials": settings.has_owlet_credentials,
            "desktop_mode": settings.desktop_mode,
            "database_path": str(settings.database_path),
            "version": _app_version(),
        }

    @app.get("/share/{token}/api/health")
    async def shared_health(token: str = Path(min_length=SHARE_TOKEN_MIN_LENGTH)) -> dict[str, object]:
        _require_share_token(token, settings)
        return {
            "ok": True,
            "collecting": bool(state.get("pollers")),
            "has_credentials": False,
            "database_path": "shared read-only view",
            "version": _app_version(),
        }

    @app.get("/api/me")
    async def me(user: dict = Depends(require_user)):
        return {"email": user["email"]}

    @app.get("/api/accounts")
    async def accounts(user: dict = Depends(require_user)):
        # Logged-out accounts stay in the DB (so re-linking reactivates them)
        # but are hidden from the picker — they're not connected.
        return {
            "accounts": [
                _public_account(account)
                for account in await store.list_accounts(user_id=user["id"])
                if account.get("status") != "disconnected"
            ]
        }

    @app.post("/api/accounts/{account_id}/profiles/refresh")
    async def refresh_profiles(account_id: int, user: dict = Depends(require_user)):
        try:
            account = await store.get_account(account_id, user_id=user["id"])
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Account not found") from exc
        if not app.state.rate_limiter.allow(f"profile-sync:{account_id}", max_hits=5, window_seconds=60):
            raise HTTPException(status_code=429, detail="Please wait before refreshing profiles again")
        try:
            profiles = await asyncio.wait_for(fetch_profiles(account["region"], account.get("refresh_token") or ""), timeout=20)
            updated = await save_profiles(store, account_id, profiles)
        except Exception as exc:
            raise HTTPException(status_code=503, detail="Could not refresh baby profiles. Your saved settings are unchanged.") from exc
        return {"account": _public_account(updated)}

    @app.patch("/api/accounts/{account_id}")
    async def update_account(
        account_id: int = Path(ge=1),
        payload: dict[str, object] = JSON_BODY,
        user: dict = Depends(require_user),
    ):
        display_name = payload.get("display_name")
        dashboard_preferences = _public_dashboard_preferences_patch(payload.get("dashboard_preferences"))
        interval_raw = payload.get("poll_interval_seconds")
        poll_interval = (
            int(interval_raw)
            if isinstance(interval_raw, int | str) and str(interval_raw) in {"5", "10", "30", "60", "300"}
            else None
        )
        try:
            current = await store.get_account(account_id, user_id=user["id"])
            if "owlet_profile_id" in payload:
                identifier = payload["owlet_profile_id"]
                profiles = (current.get("dashboard_preferences") or {}).get("owlet_profiles") or []
                if identifier is not None and (not isinstance(identifier, str) or identifier not in {p["id"] for p in profiles}):
                    raise HTTPException(status_code=400, detail="Choose a profile from this Owlet account")
                dashboard_preferences = dict(dashboard_preferences or {}, owlet_profile_id=identifier)
            account = await store.update_account_preferences(
                account_id,
                display_name=str(display_name).strip() if isinstance(display_name, str) else None,
                dashboard_preferences=dashboard_preferences,
                poll_interval_seconds=poll_interval,
                reset_baby_overrides=payload.get("use_owlet_baby_details") is True,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Account not found") from exc
        if poll_interval is not None:
            for poller in state.get("pollers", []):  # type: ignore[union-attr]
                if getattr(poller, "account_id", None) == account_id:
                    poller.interval_seconds = poll_interval
        if "owlet_profile_id" in payload or (dashboard_preferences and "history_backfill_enabled" in dashboard_preferences):
            enabled = settings.history_backfill and (account.get("dashboard_preferences") or {}).get("history_backfill_enabled", True)
            for poller in state.get("pollers", []):
                if getattr(poller, "account_id", None) == account_id:
                    await poller.restart_history(bool(enabled))
        return {"account": _public_account(account)}

    @app.get("/api/history-settings")
    async def history_settings(user: dict = Depends(require_user)):
        return {"enabled": settings.history_backfill, "days": settings.history_days}

    @app.get("/share/{token}/api/accounts")
    async def shared_accounts(token: str = Path(min_length=SHARE_TOKEN_MIN_LENGTH)):
        _require_share_token(token, settings)
        return {"accounts": [_public_account(account) for account in await _share_accounts()]}

    @app.get("/share/{token}/api/history-settings")
    async def shared_history_settings(token: str = Path(min_length=SHARE_TOKEN_MIN_LENGTH)):
        _require_share_token(token, settings)
        return {"enabled": settings.history_backfill, "days": settings.history_days}

    async def _scope(user: dict, account: int | None) -> list[int]:
        owned = [int(a["id"]) for a in await store.list_accounts(user_id=user["id"])]
        if account is None:
            return owned
        if account not in owned:
            raise HTTPException(status_code=404, detail="Not found")
        return [account]

    async def _share_accounts() -> list[dict]:
        listed = await store.list_accounts()
        active = [account for account in listed if account.get("status") != DISCONNECTED_ACCOUNT_STATUS]
        return active or listed

    async def _share_scope(account: int | None) -> list[int]:
        ids = [int(item["id"]) for item in await _share_accounts()]
        if account is None:
            return ids
        if account not in ids:
            raise HTTPException(status_code=404, detail="Not found")
        return [account]

    async def _prefs_for_ids(ids: list[int]) -> dict:
        scoped = set(ids)
        prefs = next(
            (
                account.get("dashboard_preferences")
                for account in await store.list_accounts()
                if int(account["id"]) in scoped
            ),
            None,
        )
        return prefs if isinstance(prefs, dict) else {}

    async def _link_owlet_account(payload: dict[str, object], user: dict) -> dict:
        if not app.state.rate_limiter.allow(
            f"owlet-link:{user['id']}", max_hits=5, window_seconds=3600
        ):
            raise HTTPException(status_code=429, detail="Too many link attempts; try again later")
        email = str(payload.get("email") or "").strip()
        password = str(payload.get("password") or "")
        region = str(payload.get("region") or "world").strip() or "world"
        display_name = str(payload.get("display_name") or email or "Owlet account").strip()
        if not email or not password:
            raise HTTPException(status_code=400, detail="Owlet email and password are required")
        client: OwletClient | None = None
        try:
            client = OwletClient(email=email, password=password, region=region)
            await client.connect()
            client.discard_password()
            # Re-linking the same Owlet login must refresh the existing account,
            # not spawn a duplicate that double-polls the same sock.
            existing = next(
                (
                    a
                    for a in await store.list_accounts(user_id=user["id"])
                    if str(a.get("email") or "").strip().lower() == email.lower()
                ),
                None,
            )
            if existing is not None:
                account_id = int(existing["id"])
                await store.update_account_tokens(
                    account_id,
                    api_token=client.tokens.get("api_token"),
                    api_token_expiry=client.tokens.get("expiry"),
                    refresh_token=client.tokens.get("refresh"),
                    status="active",
                )
                account = await store.get_account(account_id)
            else:
                account = await store.create_account(
                    email=email,
                    region=region,
                    display_name=display_name,
                    api_token=client.tokens.get("api_token"),
                    api_token_expiry=client.tokens.get("expiry"),
                    refresh_token=client.tokens.get("refresh"),
                    status="active",
                    user_id=user["id"],
                    # Desktop installs keep the Owlet login locally so a dead refresh
                    # token (e.g. after weeks powered off) never strands collection.
                    owlet_password=password if settings.desktop_mode else None,
                )
            account_id = int(account["id"])
            await sync_profiles(store, account_id, client)
            account = await store.get_account(account_id)
            if start_poller:
                # Exactly one poller per account: stop any already running for
                # this account (e.g. started on boot) before attaching the new client.
                live = state.setdefault("pollers", [])  # type: ignore[union-attr]
                for stale in [p for p in live if getattr(p, "account_id", None) == account_id]:
                    await stale.stop()
                    live.remove(stale)
                client_for_poller = client
                poller = Poller(
                    store=store,
                    read_once=client_for_poller.read_once,
                    interval_seconds=settings.poll_interval_seconds,
                    account_id=account_id,
                    token_snapshot=lambda client=client_for_poller: client.tokens,
                    history=history_for_client(
                        store, account_id, region, client_for_poller, settings.history_days
                    ),
                    history_interval_seconds=settings.history_interval_seconds,
                    event_sink=push.enqueue,
                )
                poller.start()
                live.append(poller)
                state.setdefault("clients", []).append(client)  # type: ignore[union-attr]
                client = None
            return account
        except HTTPException:
            raise
        except Exception as exc:
            status, message = link_error(exc)
            logger.warning("Owlet account linking failed: category=%s status=%s", type(exc).__name__, status)
            raise HTTPException(status_code=status, detail=message) from exc
        finally:
            if client is not None:
                await client.close()

    @app.post("/api/accounts")
    async def create_account(
        payload: dict[str, object] = JSON_BODY, user: dict = Depends(require_user)
    ):
        account = await _link_owlet_account(payload, user)
        return {"account": _public_account(account)}

    @app.delete("/api/accounts/{account_id}")
    async def unlink_account(
        account_id: int = Path(ge=1), user: dict = Depends(require_user)
    ):
        """Unlink an Owlet account: stop its collector and delete it with all
        of its stored history. Irreversible — the UI gates it behind a
        typed confirmation."""
        await _scope(user, account_id)  # 404s unless the user owns it
        live = state.setdefault("pollers", [])  # type: ignore[union-attr]
        for poller in [p for p in live if getattr(p, "account_id", None) == account_id]:
            await poller.stop()
            live.remove(poller)
        deleted = await store.delete_account(account_id, user_id=user["id"])
        if not deleted:
            raise HTTPException(status_code=404, detail="Not found")
        return {"ok": True}

    @app.post("/api/accounts/{account_id}/disconnect")
    async def disconnect_account(
        account_id: int = Path(ge=1), user: dict = Depends(require_user)
    ):
        """Log an Owlet account out: stop its collector and clear the stored
        login, but keep all collected history. Non-destructive — re-linking the
        same login reactivates this account with its data intact."""
        await _scope(user, account_id)  # 404s unless the user owns it
        live = state.setdefault("pollers", [])  # type: ignore[union-attr]
        for poller in [p for p in live if getattr(p, "account_id", None) == account_id]:
            await poller.stop()
            live.remove(poller)
        updated = await store.disconnect_account(account_id, user_id=user["id"])
        if not updated:
            raise HTTPException(status_code=404, detail="Not found")
        return {"ok": True}

    @app.post("/onboarding/link")
    async def onboarding_link(
        email: str = Form(),
        password: str = Form(),
        region: str = Form(default="world"),
        user: dict = Depends(require_user),
    ):
        try:
            await _link_owlet_account({"email": email, "password": password, "region": region}, user)
        except HTTPException as exc:
            return HTMLResponse(
                auth_pages.onboarding_page(
                    error=str(exc.detail),
                    desktop_mode=settings.desktop_mode,
                ),
                status_code=exc.status_code,
            )
        return RedirectResponse("/", status_code=303)

    @app.get("/api/devices")
    async def devices(
        account: int | None = Query(default=None, ge=1),
        user: dict = Depends(require_user),
    ):
        return {"devices": await store.list_devices(account_ids=await _scope(user, account))}

    @app.get("/share/{token}/api/devices")
    async def shared_devices(
        token: str = Path(min_length=SHARE_TOKEN_MIN_LENGTH),
        account: int | None = Query(default=None, ge=1),
    ):
        _require_share_token(token, settings)
        return {"devices": await store.list_devices(account_ids=await _share_scope(account))}

    @app.get("/api/device-info")
    async def device_info(
        account: int | None = Query(default=None, ge=1),
        device: str | None = Query(default=None),
        user: dict = Depends(require_user),
    ):
        """Static device facts from the latest snapshot: firmware, hardware,
        radio MACs — the once-per-change copy of the Ayla payload."""
        snapshot = await store.get_device_snapshot(
            account_ids=await _scope(user, account), device_serial=device
        )
        if snapshot is None:
            return {"info": None}
        payload = snapshot["payload"]

        def prop(name: str) -> object | None:
            value = payload.get(name)
            return value.get("value") if isinstance(value, dict) else value

        def config(field: str) -> object | None:
            raw_cfg = prop("CONFIG_STATUS")
            if isinstance(raw_cfg, str):
                try:
                    return json.loads(raw_cfg).get(field)
                except ValueError:
                    return None
            if isinstance(raw_cfg, dict):
                return raw_cfg.get(field)
            return None

        return {
            "info": {
                "device_serial": snapshot["device_serial"],
                "captured_at": snapshot["updated_at"],
                "sock_firmware": prop("oem_sock_version"),
                "base_firmware": prop("oem_base_version"),
                "flash_firmware": prop("oem_flash_version"),
                "hardware_version": prop("hardware_version"),
                "sock_mac": config("smac"),
                "base_mac": config("bmac"),
            }
        }

    @app.get("/share/{token}/api/device-info")
    async def shared_device_info(
        token: str = Path(min_length=SHARE_TOKEN_MIN_LENGTH),
        account: int | None = Query(default=None, ge=1),
        device: str | None = Query(default=None),
    ):
        _require_share_token(token, settings)
        snapshot = await store.get_device_snapshot(
            account_ids=await _share_scope(account), device_serial=device
        )
        if snapshot is None:
            return {"info": None}
        payload = snapshot["payload"]

        def prop(name: str) -> object | None:
            value = payload.get(name)
            return value.get("value") if isinstance(value, dict) else value

        def config(field: str) -> object | None:
            raw_cfg = prop("CONFIG_STATUS")
            if isinstance(raw_cfg, str):
                try:
                    return json.loads(raw_cfg).get(field)
                except ValueError:
                    return None
            if isinstance(raw_cfg, dict):
                return raw_cfg.get(field)
            return None

        return {
            "info": {
                "device_serial": snapshot["device_serial"],
                "captured_at": snapshot["updated_at"],
                "sock_firmware": prop("oem_sock_version"),
                "base_firmware": prop("oem_base_version"),
                "flash_firmware": prop("oem_flash_version"),
                "hardware_version": prop("hardware_version"),
                "sock_mac": config("smac"),
                "base_mac": config("bmac"),
            }
        }

    async def _marked_reading_responses(rows, ids, *, include_raw: bool = False):
        from app.dashboard_suspect_oxygen import mark_readings

        payloads = [_reading_response(row, include_raw=include_raw) for row in rows]
        if rows:
            stamps = [row.recorded_at for row in rows]
            pad = timedelta(seconds=NOTE_MATCH_TOLERANCE_SECONDS)
            events = await store.get_care_events(
                hours=None, limit=10000, account_ids=ids,
                start=min(stamps) - pad,
                end=max(stamps) + pad + timedelta(microseconds=1),
            )
            mark_readings(rows, payloads, events)
        return payloads

    @app.get("/api/readings")
    async def readings(
        hours: int | None = Query(default=None, ge=1, le=24 * 365),
        limit: int = Query(default=5000, ge=1, le=100_000),
        include_raw: bool = Query(default=False),
        device: str | None = Query(default=None),
        account: int | None = Query(default=None, ge=1),
        user: dict = Depends(require_user),
    ):
        ids = await _scope(user, account)
        rows = (
            await store.get_readings(hours=hours, limit=limit, device_serial=device, account_ids=ids)
            if include_raw
            else await store.get_analysis_readings(hours=hours, limit=limit, device_serial=device, account_ids=ids)
        )
        return await _marked_reading_responses(rows, ids, include_raw=include_raw)

    @app.get("/api/export/readings.csv")
    async def export_readings_csv(
        hours: int | None = Query(default=None, ge=1, le=24 * 365),
        start: str | None = Query(default=None),
        end: str | None = Query(default=None),
        device: str | None = Query(default=None),
        account: int | None = Query(default=None, ge=1),
        user: dict = Depends(require_user),
    ) -> StreamingResponse:
        """Download readings as CSV, oldest first: everything by default, the
        last `hours` (counted back from the newest reading, like /api/readings),
        or an explicit start/end range. Streamed, so a long history neither sits
        in server memory nor has to load into the browser first."""
        ids = await _scope(user, account)
        since, until = _export_time(start, "start"), _export_time(end, "end")
        if hours is not None and (since or until):
            raise HTTPException(status_code=400, detail="Use either hours or start/end, not both")

        async def body():
            yield _csv_lines([list(EXPORT_COLUMNS)])
            async for batch in store.iter_analysis_readings(
                account_ids=ids, hours=hours, start=since, end=until, device_serial=device
            ):
                rows = (_reading_response(reading) for reading in batch)
                yield _csv_lines([[_csv_cell(row[column]) for column in EXPORT_COLUMNS] for row in rows])

        filename = f"owlet-readings-{datetime.now(timezone.utc):%Y-%m-%d}.csv"
        return StreamingResponse(
            body(),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "no-store",
            },
        )

    @app.get("/share/{token}/api/readings")
    async def shared_readings(
        token: str = Path(min_length=SHARE_TOKEN_MIN_LENGTH),
        hours: int | None = Query(default=None, ge=1, le=24 * 365),
        limit: int = Query(default=5000, ge=1, le=100_000),
        device: str | None = Query(default=None),
        account: int | None = Query(default=None, ge=1),
    ):
        _require_share_token(token, settings)
        ids = await _share_scope(account)
        rows = await store.get_analysis_readings(
            hours=hours,
            limit=limit,
            device_serial=device,
            account_ids=ids,
        )
        return await _marked_reading_responses(rows, ids)

    @app.get("/api/summary")
    async def summary(
        hours: int | None = Query(default=None, ge=1, le=24 * 365),
        device: str | None = Query(default=None),
        account: int | None = Query(default=None, ge=1),
        user: dict = Depends(require_user),
    ):
        return await store.get_summary(
            hours=hours, device_serial=device, account_ids=await _scope(user, account)
        )

    @app.get("/share/{token}/api/summary")
    async def shared_summary(
        token: str = Path(min_length=SHARE_TOKEN_MIN_LENGTH),
        hours: int | None = Query(default=None, ge=1, le=24 * 365),
        device: str | None = Query(default=None),
        account: int | None = Query(default=None, ge=1),
    ):
        _require_share_token(token, settings)
        return await store.get_summary(
            hours=hours, device_serial=device, account_ids=await _share_scope(account)
        )

    @app.get("/api/insights")
    async def insights(
        hours: int | None = Query(default=None, ge=1, le=24 * 365),
        device: str | None = Query(default=None),
        account: int | None = Query(default=None, ge=1),
        user: dict = Depends(require_user),
    ):
        ids = await _scope(user, account)
        rows = await store.get_analysis_readings(hours=hours, limit=100_000, device_serial=device, account_ids=ids)
        rows = await store.exclude_challenge_readings(rows, account_ids=ids)
        return build_insights(rows)

    @app.get("/share/{token}/api/insights")
    async def shared_insights(
        token: str = Path(min_length=SHARE_TOKEN_MIN_LENGTH),
        hours: int | None = Query(default=None, ge=1, le=24 * 365),
        device: str | None = Query(default=None),
        account: int | None = Query(default=None, ge=1),
    ):
        _require_share_token(token, settings)
        ids = await _share_scope(account)
        rows = await store.get_analysis_readings(
            hours=hours, limit=100_000, device_serial=device, account_ids=ids
        )
        rows = await store.exclude_challenge_readings(rows, account_ids=ids)
        return build_insights(rows)

    async def _prefs_for(user: dict, ids: list[int]) -> dict:
        accounts = await store.list_accounts(user_id=user["id"])
        scoped = set(ids)
        prefs = next(
            (a.get("dashboard_preferences") for a in accounts if int(a["id"]) in scoped),
            None,
        )
        return prefs if isinstance(prefs, dict) else {}

    async def _o2_thresholds_for(user: dict, ids: list[int]) -> tuple[int, int]:
        """The account's oxygen tiers, so rollup counters match what the pages
        paint. Falls back to the shipped defaults when nothing is configured."""
        return resolve_o2_thresholds(await _prefs_for(user, ids))

    @app.get("/api/rollups")
    async def rollups(
        bucket: Literal["5m", "10m", "15m", "30m", "hour", "6h", "12h", "day"] = Query(default="hour"),
        hours: int | None = Query(default=None, ge=1, le=24 * 365),
        device: str | None = Query(default=None),
        account: int | None = Query(default=None, ge=1),
        user: dict = Depends(require_user),
    ):
        ids = await _scope(user, account)
        o2_warn, o2_critical = await _o2_thresholds_for(user, ids)
        # History is immutable; only the newest bucket moves. A short server-side
        # cache turns repeat loads (every page needs rollups) into instant hits.
        # Thresholds are part of the key so retuning them re-counts immediately.
        key = (tuple(ids), bucket, hours, device, o2_warn, o2_critical)
        cached = rollup_cache.get(key)
        now_monotonic = time.monotonic()
        if cached and now_monotonic - cached[0] < 45:
            payload = cached[1]
        else:
            values = None
            if hours == 336 and device is None and len(ids) == 1 and bucket in RHYTHM_BUCKETS:
                values = await rhythm_rollups.get(ids[0], bucket, (o2_warn, o2_critical))
            if values is None:
                # 300k covers a gapless 14-day window at the 5s poll cadence.
                rows = await store.get_analysis_readings(
                    hours=hours, limit=300_000, device_serial=device, account_ids=ids
                )
                rows = await store.exclude_challenge_readings(rows, account_ids=ids)
                values = build_rollups(rows, bucket=bucket, o2_warn=o2_warn, o2_critical=o2_critical)
            payload = {"bucket": bucket, "rollups": values}
            rollup_cache[key] = (now_monotonic, payload)
            while len(rollup_cache) > 64:
                rollup_cache.pop(next(iter(rollup_cache)))
        prefs = await _prefs_for(user, ids)
        from app.dashboard_suspect_oxygen import annotate_rollups

        labeled = {
            "bucket": payload["bucket"],
            "rollups": await annotate_rollups(
                store,
                relabel_rollups(payload["rollups"], display_timezone(prefs)),
                bucket, ids, device,
            ),
        }
        return JSONResponse(labeled, headers={"Cache-Control": "private, max-age=30"})

    @app.get("/share/{token}/api/rollups")
    async def shared_rollups(
        token: str = Path(min_length=SHARE_TOKEN_MIN_LENGTH),
        bucket: Literal["5m", "10m", "15m", "30m", "hour", "6h", "12h", "day"] = Query(default="hour"),
        hours: int | None = Query(default=None, ge=1, le=24 * 365),
        device: str | None = Query(default=None),
        account: int | None = Query(default=None, ge=1),
    ):
        _require_share_token(token, settings)
        ids = await _share_scope(account)
        o2_warn, o2_critical = resolve_o2_thresholds(await _prefs_for_ids(ids))
        rows = await store.get_analysis_readings(
            hours=hours, limit=300_000, device_serial=device, account_ids=ids
        )
        rows = await store.exclude_challenge_readings(rows, account_ids=ids)
        prefs = await _prefs_for_ids(ids)
        from app.dashboard_suspect_oxygen import annotate_rollups

        return {
            "bucket": bucket,
            "rollups": await annotate_rollups(
                store,
                relabel_rollups(
                    build_rollups(rows, bucket=bucket, o2_warn=o2_warn, o2_critical=o2_critical),
                    display_timezone(prefs),
                ),
                bucket, ids, device,
            ),
        }


    @app.get("/api/notifications")
    async def notifications(
        hours: int | None = Query(default=None, ge=1, le=24 * 365),
        limit: int = Query(default=50, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
        device: str | None = Query(default=None),
        account: int | None = Query(default=None, ge=1),
        user: dict = Depends(require_user),
    ):
        return await store.get_notifications(
            hours=hours,
            limit=limit,
            offset=offset,
            device_serial=device,
            account_ids=await _scope(user, account),
        )

    @app.get("/share/{token}/api/notifications")
    async def shared_notifications(
        token: str = Path(min_length=SHARE_TOKEN_MIN_LENGTH),
        hours: int | None = Query(default=None, ge=1, le=24 * 365),
        limit: int = Query(default=50, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
        device: str | None = Query(default=None),
        account: int | None = Query(default=None, ge=1),
    ):
        _require_share_token(token, settings)
        return await store.get_notifications(
            hours=hours,
            limit=limit,
            offset=offset,
            device_serial=device,
            account_ids=await _share_scope(account),
        )

    @app.get("/api/oxygen-challenges")
    async def oxygen_challenges(
        hours: int | None = Query(default=None, ge=1, le=24 * 365),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
        device: str | None = Query(default=None),
        account: int | None = Query(default=None, ge=1),
        user: dict = Depends(require_user),
    ):
        return await store.get_oxygen_challenges(
            hours=hours,
            limit=limit,
            offset=offset,
            device_serial=device,
            account_ids=await _scope(user, account),
        )

    @app.get("/share/{token}/api/oxygen-challenges")
    async def shared_oxygen_challenges(
        token: str = Path(min_length=SHARE_TOKEN_MIN_LENGTH),
        hours: int | None = Query(default=None, ge=1, le=24 * 365),
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
        device: str | None = Query(default=None),
        account: int | None = Query(default=None, ge=1),
    ):
        _require_share_token(token, settings)
        return await store.get_oxygen_challenges(
            hours=hours,
            limit=limit,
            offset=offset,
            device_serial=device,
            account_ids=await _share_scope(account),
        )

    @app.post("/api/oxygen-challenges")
    async def create_oxygen_challenge(
        payload: dict[str, object] = JSON_BODY,
        user: dict = Depends(require_user),
    ):
        start_time = payload.get("start_time")
        if not isinstance(start_time, str):
            raise HTTPException(status_code=400, detail="start_time is required")
        end_time = payload.get("end_time")
        account_id = payload.get("account_id")
        requested = (
            int(account_id)
            if isinstance(account_id, int | str) and str(account_id).isdecimal()
            else None
        )
        ids = await _scope(user, requested)
        if not ids:
            raise HTTPException(status_code=400, detail="Link an Owlet account first")
        target_account_id = ids[0]
        try:
            return await store.create_oxygen_challenge(
                start_time=start_time,
                end_time=end_time if isinstance(end_time, str) else None,
                label=str(payload.get("label") or "Oxygen challenge"),
                notes=str(payload.get("notes") or ""),
                account_id=target_account_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="start_time and end_time must be ISO 8601 timestamps with a four-digit year from 2000 to 2100") from exc

    @app.get("/api/oxygen-challenges/{challenge_id}")
    async def oxygen_challenge(
        challenge_id: int = Path(ge=1),
        user: dict = Depends(require_user),
    ):
        try:
            return await store.get_oxygen_challenge(
                challenge_id, account_ids=await _scope(user, None)
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Challenge not found") from exc

    @app.get("/share/{token}/api/oxygen-challenges/{challenge_id}")
    async def shared_oxygen_challenge(
        token: str = Path(min_length=SHARE_TOKEN_MIN_LENGTH),
        challenge_id: int = Path(ge=1),
    ):
        _require_share_token(token, settings)
        try:
            return await store.get_oxygen_challenge(
                challenge_id, account_ids=await _share_scope(None)
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Challenge not found") from exc

    @app.patch("/api/oxygen-challenges/{challenge_id}")
    async def update_oxygen_challenge(
        challenge_id: int = Path(ge=1),
        payload: dict[str, object] = JSON_BODY,
        user: dict = Depends(require_user),
    ):
        start_value = payload.get("start_time")
        end_value = payload.get("end_time")
        start_time = start_value if isinstance(start_value, str) else None
        end_time = end_value if isinstance(end_value, str) else None
        clear_end_time = "end_time" in payload and not end_time
        try:
            await store.get_oxygen_challenge(  # ownership check -> KeyError
                challenge_id, account_ids=await _scope(user, None)
            )
            return await store.update_oxygen_challenge(
                challenge_id,
                start_time=start_time,
                end_time=end_time,
                label=str(payload["label"]) if "label" in payload else None,
                notes=str(payload["notes"]) if "notes" in payload else None,
                clear_end_time=clear_end_time,
            )
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="Challenge not found") from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="start_time and end_time must be ISO 8601 timestamps with a four-digit year from 2000 to 2100") from exc

    @app.delete("/api/oxygen-challenges/{challenge_id}")
    async def delete_oxygen_challenge(
        challenge_id: int = Path(ge=1),
        user: dict = Depends(require_user),
    ):
        deleted = await store.delete_oxygen_challenge(
            challenge_id, account_ids=await _scope(user, None)
        )
        if not deleted:
            raise HTTPException(status_code=404, detail="Challenge not found")
        return {"ok": True}

    @app.get("/api/readings/window")
    async def readings_window(
        around: str = Query(min_length=10),
        span: int = Query(default=45, ge=5, le=24 * 60),
        account: int | None = Query(default=None, ge=1),
        user: dict = Depends(require_user),
    ):
        """A precise slice around a moment — feeds the focus modal without
        dragging the whole history over the wire."""
        try:
            center = datetime.fromisoformat(around.replace("Z", "+00:00"))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid timestamp") from exc
        if center.tzinfo is None:
            center = center.replace(tzinfo=timezone.utc)
        half = timedelta(minutes=span / 2)
        try:
            window_start, window_end = center - half, center + half
        except OverflowError as exc:
            raise HTTPException(status_code=400, detail="Invalid timestamp") from exc
        rows = await store.get_readings_window(
            start=window_start,
            end=window_end,
            account_ids=await _scope(user, account),
        )
        return [_reading_response(row) for row in rows]

    @app.get("/share/{token}/api/readings/window")
    async def shared_readings_window(
        token: str = Path(min_length=SHARE_TOKEN_MIN_LENGTH),
        around: str = Query(min_length=10),
        span: int = Query(default=45, ge=5, le=24 * 60),
        account: int | None = Query(default=None, ge=1),
    ):
        _require_share_token(token, settings)
        try:
            center = datetime.fromisoformat(around.replace("Z", "+00:00"))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid timestamp") from exc
        if center.tzinfo is None:
            center = center.replace(tzinfo=timezone.utc)
        half = timedelta(minutes=span / 2)
        try:
            window_start, window_end = center - half, center + half
        except OverflowError as exc:
            raise HTTPException(status_code=400, detail="Invalid timestamp") from exc
        rows = await store.get_readings_window(
            start=window_start,
            end=window_end,
            account_ids=await _share_scope(account),
        )
        return [_reading_response(row) for row in rows]

    async def _oxygen_dips_window_payload(
        *,
        around: str,
        span: int,
        ids: list[int],
        prefs: dict,
    ) -> dict:
        try:
            center = datetime.fromisoformat(around.replace("Z", "+00:00"))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="Invalid timestamp") from exc
        if center.tzinfo is None:
            center = center.replace(tzinfo=timezone.utc)
        half = timedelta(minutes=span / 2)
        try:
            window_start, window_end = center - half, center + half
        except OverflowError as exc:
            raise HTTPException(status_code=400, detail="Invalid timestamp") from exc
        o2_warn, o2_critical = resolve_o2_thresholds(prefs)
        rows = await store.get_readings_window(
            start=window_start,
            end=window_end,
            account_ids=ids,
        )
        movement_source = movement_source_from_prefs(prefs)
        dips = dips_overlapping_window(
            find_raw_oxygen_dips(
                rows,
                o2_warn=o2_warn,
                movement_source=movement_source,
            ),
            window_start,
            window_end,
        )
        events = group_dips_into_events(dips)
        from app.oxygen_dip_clusters import (
            attach_cluster_fields_to_dip_dicts,
            group_dips_into_stretches,
        )

        dip_payloads = []
        for dip in dips:
            payload = dip.to_dict()
            payload["samples"] = dip_trace_samples(
                dip, rows, movement_source=movement_source
            )
            dip_payloads.append(payload)
        dip_payloads = attach_cluster_fields_to_dip_dicts(
            dip_payloads,
            group_dips_into_stretches(dips),
            warn=o2_warn,
        )
        note_pad = timedelta(seconds=NOTE_MATCH_TOLERANCE_SECONDS)
        care_events = await store.get_care_events(
            hours=None,
            limit=2000,
            account_ids=ids,
            start=window_start - note_pad,
            end=window_end + note_pad,
        )
        annotated, unmatched = attach_notes_to_dip_dicts(dip_payloads, care_events)
        from app.dashboard_suspect_oxygen import note_windows

        suspect_windows = note_windows(care_events)
        for dip, item in zip(dips, annotated, strict=True):
            moment = dip.lowest_oxygen_at
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=timezone.utc)
            if any(start <= moment <= end for start, end in suspect_windows):
                item["oxygen_suspect"] = True
        return {
            "o2_warn": o2_warn,
            "o2_critical": o2_critical,
            "movement_artifact_threshold": MOVEMENT_ARTIFACT_THRESHOLD,
            "dips": annotated,
            "events": [event.to_dict() for event in events],
            "unmatched_notes": unmatched,
        }

    @app.get("/api/oxygen-dips/window")
    async def oxygen_dips_window(
        around: str = Query(min_length=10),
        span: int = Query(default=45, ge=5, le=24 * 60),
        account: int | None = Query(default=None, ge=1),
        user: dict = Depends(require_user),
    ):
        """Individual raw O2 dips around a moment, for the focus inspection view."""
        ids = await _scope(user, account)
        prefs = await _prefs_for(user, ids)
        return await _oxygen_dips_window_payload(
            around=around, span=span, ids=ids, prefs=prefs
        )

    @app.get("/share/{token}/api/oxygen-dips/window")
    async def shared_oxygen_dips_window(
        token: str = Path(min_length=SHARE_TOKEN_MIN_LENGTH),
        around: str = Query(min_length=10),
        span: int = Query(default=45, ge=5, le=24 * 60),
        account: int | None = Query(default=None, ge=1),
    ):
        _require_share_token(token, settings)
        ids = await _share_scope(account)
        prefs = await _prefs_for_ids(ids)
        return await _oxygen_dips_window_payload(
            around=around, span=span, ids=ids, prefs=prefs
        )

    async def _oxygen_dips_pdf_response(
        *,
        ids: list[int],
        prefs: dict,
        date_value: str | None,
        device: str | None,
        tz_name: str | None,
        min_duration_seconds: int,
    ) -> Response:
        tz = resolve_report_timezone(tz_name, prefs)
        extracted_at = datetime.now(tz)
        today = extracted_at.date()
        if date_value:
            token = date_value.strip().lower()
            if token == TODAY_DATE_TOKEN:
                report_day = today
            else:
                try:
                    report_day = date.fromisoformat(date_value)
                except ValueError as exc:
                    raise HTTPException(
                        status_code=400, detail="date must be today or YYYY-MM-DD"
                    ) from exc
        else:
            report_day = today - timedelta(days=1)
        day_start, day_end = local_day_bounds(report_day, tz)
        partial_day = report_day == today
        window_end = extracted_at.astimezone(day_end.tzinfo) if partial_day else day_end
        report_day_end = window_end + EXTRACTION_END_SLACK if partial_day else day_end
        feed_lookback = timedelta(
            minutes=FEED_CONTEXT_LOOKBACK_MINUTES + FEED_CYCLE_WINDOW_MINUTES
        )
        care_events = await store.get_care_events(
            hours=None,
            limit=2000,
            account_ids=ids,
            start=day_start - feed_lookback,
            end=report_day_end
            + timedelta(minutes=FEED_CYCLE_WINDOW_MINUTES)
            + timedelta(seconds=NOTE_MATCH_TOLERANCE_SECONDS),
        )
        query_start, query_end = feed_context_reading_bounds(
            day_start=day_start,
            day_end=report_day_end,
            care_events=care_events,
            pad=DAY_CONTEXT_PADDING,
            lookahead_minutes=FEED_CYCLE_WINDOW_MINUTES,
        )
        if partial_day:
            query_end = min(query_end, window_end + EXTRACTION_END_SLACK)
        o2_warn, o2_critical = resolve_o2_thresholds(prefs)
        rows = await store.get_analysis_readings(
            hours=None,
            limit=100_000,
            device_serial=device,
            account_ids=ids,
            start=query_start,
            end=query_end,
        )
        report = build_dip_report(
            rows,
            o2_warn=o2_warn,
            o2_critical=o2_critical,
            movement_source=movement_source_from_prefs(prefs),
            day_start=day_start,
            day_end=report_day_end,
            min_duration_seconds=min_duration_seconds,
            care_events=care_events,
            tz=tz,
        )
        baby_name = prefs.get("baby_name") if isinstance(prefs.get("baby_name"), str) else None
        pdf_bytes = render_oxygen_dip_pdf(
            report,
            day_iso=report_day.isoformat(),
            tz=tz,
            baby_name=baby_name.strip() if baby_name else None,
            window_start=day_start,
            window_end=window_end,
            extracted_at=extracted_at,
            partial_day=partial_day,
        )
        filename = (
            pdf_filename(
                report_day.isoformat(),
                extracted_at,
                tz,
                min_duration_seconds=min_duration_seconds,
            )
            if partial_day
            else pdf_filename(
                report_day.isoformat(), min_duration_seconds=min_duration_seconds
            )
        )
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "no-store",
            },
        )

    @app.get("/api/reports/oxygen-dips.pdf")
    async def oxygen_dips_pdf(
        date_value: str | None = Query(default=None, alias="date"),
        device: str | None = Query(default=None),
        account: int | None = Query(default=None, ge=1),
        tz: str | None = Query(default=None),
        min_duration_seconds: int = Query(default=0, ge=0, le=MIN_DURATION_SECONDS_MAX),
        user: dict = Depends(require_user),
    ) -> Response:
        """PDF of one local day's O2 dips. Defaults to yesterday in the resolved timezone."""
        ids = await _scope(user, account)
        prefs = await _prefs_for(user, ids)
        return await _oxygen_dips_pdf_response(
            ids=ids,
            prefs=prefs,
            date_value=date_value,
            device=device,
            tz_name=tz,
            min_duration_seconds=min_duration_seconds,
        )

    @app.get("/share/{token}/api/reports/oxygen-dips.pdf")
    async def shared_oxygen_dips_pdf(
        token: str = Path(min_length=SHARE_TOKEN_MIN_LENGTH),
        date_value: str | None = Query(default=None, alias="date"),
        device: str | None = Query(default=None),
        account: int | None = Query(default=None, ge=1),
        tz: str | None = Query(default=None),
        min_duration_seconds: int = Query(default=0, ge=0, le=MIN_DURATION_SECONDS_MAX),
    ) -> Response:
        _require_share_token(token, settings)
        ids = await _share_scope(account)
        prefs = await _prefs_for_ids(ids)
        return await _oxygen_dips_pdf_response(
            ids=ids,
            prefs=prefs,
            date_value=date_value,
            device=device,
            tz_name=tz,
            min_duration_seconds=min_duration_seconds,
        )

    async def _weekly_pdf_response(
        *,
        ids: list[int],
        prefs: dict,
        start_value: str | None,
        end_value: str | None,
        device: str | None,
        tz_name: str | None,
    ) -> Response:
        tz = resolve_report_timezone(tz_name, prefs)
        extracted_at = datetime.now(tz)
        try:
            start_day, end_day = resolve_weekly_range(
                start_value=start_value,
                end_value=end_value,
                today=extracted_at.date(),
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        range_start, _unused = local_day_bounds(start_day, tz)
        _unused_start, range_end = local_day_bounds(end_day, tz)
        if end_day == extracted_at.date():
            range_end = extracted_at.astimezone(range_end.tzinfo)
        o2_warn, o2_critical = resolve_o2_thresholds(prefs)
        feed_lookback = timedelta(
            minutes=FEED_CONTEXT_LOOKBACK_MINUTES + FEED_CYCLE_WINDOW_MINUTES
        )
        care_events = await store.get_care_events(
            hours=None,
            limit=4000,
            account_ids=ids,
            start=range_start - feed_lookback,
            end=range_end
            + timedelta(minutes=FEED_CYCLE_WINDOW_MINUTES)
            + timedelta(seconds=NOTE_MATCH_TOLERANCE_SECONDS),
        )
        query_start, query_end = feed_context_reading_bounds(
            day_start=range_start,
            day_end=range_end,
            care_events=care_events,
            pad=DAY_CONTEXT_PADDING,
            lookahead_minutes=FEED_CYCLE_WINDOW_MINUTES,
        )
        rows = await store.get_analysis_readings(
            hours=None,
            limit=200_000,
            device_serial=device,
            account_ids=ids,
            start=query_start,
            end=query_end,
        )
        from app.oxygen_dip_weekly import build_weekly_report

        report = build_weekly_report(
            readings=rows,
            care_events=care_events,
            start_day=start_day,
            end_day=end_day,
            tz=tz,
            o2_warn=o2_warn,
            o2_critical=o2_critical,
            movement_source=movement_source_from_prefs(prefs),
            extracted_at=extracted_at,
        )
        baby_name = prefs.get("baby_name") if isinstance(prefs.get("baby_name"), str) else None
        pdf_bytes = render_weekly_oxygen_pdf(
            report,
            tz=tz,
            baby_name=baby_name.strip() if baby_name else None,
            extracted_at=extracted_at,
        )
        filename = weekly_pdf_filename(start_day.isoformat(), end_day.isoformat())
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={
                "Content-Disposition": f'attachment; filename="{filename}"',
                "Cache-Control": "no-store",
            },
        )

    @app.get("/api/report/weekly")
    async def weekly_oxygen_pdf(
        start: str | None = Query(default=None),
        end: str | None = Query(default=None),
        device: str | None = Query(default=None),
        account: int | None = Query(default=None, ge=1),
        tz: str | None = Query(default=None),
        user: dict = Depends(require_user),
    ) -> Response:
        """PDF of a Monday-start week, or an explicit start/end date range."""
        ids = await _scope(user, account)
        prefs = await _prefs_for(user, ids)
        return await _weekly_pdf_response(
            ids=ids,
            prefs=prefs,
            start_value=start,
            end_value=end,
            device=device,
            tz_name=tz,
        )

    @app.get("/share/{token}/api/report/weekly")
    async def shared_weekly_oxygen_pdf(
        token: str = Path(min_length=SHARE_TOKEN_MIN_LENGTH),
        start: str | None = Query(default=None),
        end: str | None = Query(default=None),
        device: str | None = Query(default=None),
        account: int | None = Query(default=None, ge=1),
        tz: str | None = Query(default=None),
    ) -> Response:
        _require_share_token(token, settings)
        ids = await _share_scope(account)
        prefs = await _prefs_for_ids(ids)
        return await _weekly_pdf_response(
            ids=ids,
            prefs=prefs,
            start_value=start,
            end_value=end,
            device=device,
            tz_name=tz,
        )

    @app.post("/api/notifications/read")
    async def mark_notifications_read(account: int | None = Query(default=None, ge=1), user: dict = Depends(require_user)):
        marked = await store.mark_notifications_read(account_ids=await _scope(user, account))
        return {"ok": True, "marked": marked}

    # Web Push: signed-in users only, and deliberately no /share/ twins — a
    # read-only link must never be able to register a device.
    @app.get("/api/push/config")
    async def push_config(user: dict = Depends(require_user)):
        return {
            "enabled": push.available,
            "public_key": push.public_key if push.available else None,
        }

    push_categories = {
        "battery": PUSH_BATTERY, "base_power": PUSH_BASE_POWER,
        "oxygen": PUSH_OXYGEN, "monitoring": PUSH_MONITORING,
        "dip_note": PUSH_DIP_NOTE,
    }

    def _push_preferences(mask: int) -> dict[str, bool]:
        return {name: bool(mask & bit) for name, bit in push_categories.items()}

    def _push_endpoint(payload: dict[str, object]) -> str:
        endpoint = str(payload.get("endpoint") or "").strip()
        if len(endpoint) > 2048 or not is_allowed_endpoint(endpoint):
            raise HTTPException(status_code=400, detail="Unsupported push endpoint")
        return endpoint

    @app.post("/api/push/subscribe")
    async def push_subscribe(
        request: Request, payload: dict[str, object] = JSON_BODY, user: dict = Depends(require_user)
    ):
        if not push.available:
            raise HTTPException(status_code=404, detail="Web Push is not enabled on this server")
        if not app.state.rate_limiter.allow(f"push-sub:{user['id']}", max_hits=20, window_seconds=3600):
            raise HTTPException(status_code=429, detail="Too many attempts; try again later")
        endpoint = _push_endpoint(payload)
        keys = payload.get("keys")
        p256dh = str(keys.get("p256dh") or "") if isinstance(keys, dict) else ""
        auth = str(keys.get("auth") or "") if isinstance(keys, dict) else ""
        if not (0 < len(p256dh) <= 256 and 0 < len(auth) <= 128):
            raise HTTPException(status_code=400, detail="Invalid subscription keys")
        label = str(payload.get("label") or "")[:80]
        # Tie the device to this login so signing out can switch it off server-side.
        session = request.cookies.get(SESSION_COOKIE)
        saved = await push.store.save_subscription(
            user["id"],
            endpoint=endpoint,
            p256dh=p256dh,
            auth=auth,
            label=label,
            session_hash=hash_token(session) if session else None,
        )
        if not saved:
            raise HTTPException(status_code=409, detail="Too many devices; remove one first")
        info = await push.store.get_subscription(endpoint, user_id=user["id"])
        if info is None:
            raise HTTPException(status_code=404, detail="This device is not subscribed")
        return {"ok": True, **_push_preferences(info["event_mask"])}

    @app.post("/api/push/preferences")
    async def push_preferences(payload: dict[str, object] = JSON_BODY, user: dict = Depends(require_user)):
        if not push.available:
            raise HTTPException(status_code=404, detail="Web Push is not enabled on this server")
        endpoint = _push_endpoint(payload)
        mask, changed = 0, 0
        for name, bit in push_categories.items():
            if name not in payload:
                continue
            enabled = payload[name]
            if not isinstance(enabled, bool):
                raise HTTPException(status_code=422, detail="Alert choices must be true or false")
            changed |= bit
            if enabled:
                mask |= bit
        if not changed:
            raise HTTPException(status_code=422, detail="No alert choices were provided")
        saved = await push.store.set_event_mask(
            endpoint, user_id=user["id"], event_mask=mask, preserve_mask=PUSH_ALL_CATEGORIES & ~changed,
        )
        if saved is None:
            raise HTTPException(status_code=404, detail="This device is not subscribed")
        return {"ok": True, **_push_preferences(saved)}

    @app.post("/api/push/unsubscribe")
    async def push_unsubscribe(payload: dict[str, object] = JSON_BODY, user: dict = Depends(require_user)):
        endpoint = str(payload.get("endpoint") or "").strip()
        removed = await push.store.delete_subscription(endpoint, user_id=user["id"])
        return {"ok": True, "removed": removed}

    @app.post("/api/push/test")
    async def push_test(payload: dict[str, object] = JSON_BODY, user: dict = Depends(require_user)):
        if not push.available:
            raise HTTPException(status_code=404, detail="Web Push is not enabled on this server")
        if not app.state.rate_limiter.allow(f"push-test:{user['id']}", max_hits=5, window_seconds=600):
            raise HTTPException(status_code=429, detail="Too many test notifications; try again later")
        endpoint = str(payload.get("endpoint") or "").strip()
        subscription = await push.store.get_subscription(endpoint, user_id=user["id"])
        if subscription is None:
            raise HTTPException(status_code=404, detail="This device is not subscribed")
        result = await push.send_test(subscription)
        if result == "gone":
            raise HTTPException(status_code=410, detail="This device's subscription expired; enable it again")
        if result != "sent":
            raise HTTPException(status_code=502, detail="The push service did not accept the notification")
        return {"ok": True}

    @app.get("/api/events")
    async def care_events(
        hours: int | None = Query(default=48, ge=1, le=24 * 365),
        limit: int = Query(default=500, ge=1, le=2000),
        account: int | None = Query(default=None, ge=1),
        user: dict = Depends(require_user),
    ):
        ids = await _scope(user, account)
        events = await store.get_care_events(hours=hours, limit=limit, account_ids=ids)
        prefs = await _prefs_for(user, ids)
        return {"events": relabel_feed_events(events, display_timezone(prefs))}

    @app.get("/share/{token}/api/events")
    async def shared_care_events(
        token: str = Path(min_length=SHARE_TOKEN_MIN_LENGTH),
        hours: int | None = Query(default=48, ge=1, le=24 * 365),
        limit: int = Query(default=500, ge=1, le=2000),
        account: int | None = Query(default=None, ge=1),
    ):
        _require_share_token(token, settings)
        ids = await _share_scope(account)
        events = await store.get_care_events(hours=hours, limit=limit, account_ids=ids)
        prefs = await _prefs_for_ids(ids)
        return {"events": relabel_feed_events(events, display_timezone(prefs))}

    @app.post("/api/events")
    async def create_care_event(
        payload: dict[str, object] = JSON_BODY,
        user: dict = Depends(require_user),
    ):
        kind = str(payload.get("kind") or "").strip()
        if not kind or len(kind) > 60:
            raise HTTPException(status_code=400, detail="kind is required (max 60 chars)")
        at = payload.get("at")
        try:
            note = _care_event_note_from_payload(kind, payload.get("note"))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        method = str(payload.get("method") or "").strip()
        if method not in ("", "bottle", "nursing", "solids"):
            method = ""
        amount_ml = parse_feed_amount_ml(payload)
        thickener_ml = parse_thickener_ml(payload.get("thickener_ml"))
        thickener_name = parse_thickener_name(payload.get("thickener_name"))
        duration_min = payload.get("duration_min")
        duration_min = (
            round(float(duration_min), 1)
            if isinstance(duration_min, (int, float)) and 0 < float(duration_min) <= 180
            else None
        )
        ends_at = None
        if kind == CARE_EVENT_FEED_KIND:
            try:
                start_at = _payload_feed_start(
                    payload,
                    at if isinstance(at, str) and at else datetime.now(timezone.utc),
                )
                _ends_provided, ends_at = _payload_feed_end(payload)
                ends_at, duration_min = _normalized_feed_times(
                    start_at=start_at,
                    ends_at=ends_at,
                    duration_min=payload.get("duration_min"),
                )
                at = start_at.isoformat()
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        account_id = payload.get("account_id")
        requested = (
            int(account_id)
            if isinstance(account_id, int | str) and str(account_id).isdecimal()
            else None
        )
        ids = await _scope(user, requested)
        if not ids:
            raise HTTPException(status_code=400, detail="Link an Owlet account first")
        dip_start_at = payload.get("dip_start_at")
        dip_end_at = payload.get("dip_end_at")
        note_at = at if isinstance(at, str) and at else datetime.now(timezone.utc)
        if kind == CARE_EVENT_DIP_NOTE_KIND:
            dip_start_at, dip_end_at = sanitize_dip_note_snapshot(
                note_at=note_at,
                dip_start_at=dip_start_at,
                dip_end_at=dip_end_at,
            )
        if kind == CARE_EVENT_DIP_NOTE_KIND and not note.strip():
            raise HTTPException(status_code=400, detail="note is required")
        try:
            event = await store.create_care_event(
                account_id=ids[0],
                at=note_at,
                kind=kind,
                note=note,
                method=method,
                amount_ml=amount_ml,
                duration_min=duration_min,
                dip_start_at=dip_start_at if isinstance(dip_start_at, str) else None,
                dip_end_at=dip_end_at if isinstance(dip_end_at, str) else None,
                thickener_ml=thickener_ml,
                thickener_name=thickener_name,
                ends_at=ends_at,
            )
        except (ValueError, OverflowError) as exc:   # Overflow: a moment UTC cannot hold
            raise HTTPException(status_code=400, detail="Invalid timestamp") from exc
        prefs = await _prefs_for(user, ids)
        relabel_feed_events([event], display_timezone(prefs))
        return {"event": event}

    @app.patch("/api/events/{event_id}")
    async def update_care_event(
        event_id: int = Path(ge=1),
        payload: dict[str, object] = JSON_BODY,
        user: dict = Depends(require_user),
    ):
        ids = await _scope(user, None)
        existing = await store.get_care_event(event_id, account_ids=ids)
        if existing is None:
            raise HTTPException(status_code=404, detail="Event not found")
        note = payload.get("note")
        at = payload.get("at")
        dip_start_at = payload.get("dip_start_at")
        dip_end_at = payload.get("dip_end_at")
        snapshot_in_payload = "dip_start_at" in payload or "dip_end_at" in payload
        time_in_payload = isinstance(at, str) and bool(at)
        clear_dip_window = False
        if existing.get("kind") == CARE_EVENT_DIP_NOTE_KIND and (
            snapshot_in_payload or time_in_payload
        ):
            snapshot_start = (
                dip_start_at
                if isinstance(dip_start_at, str)
                else existing.get("dip_start_at")
            )
            snapshot_end = (
                dip_end_at if isinstance(dip_end_at, str) else existing.get("dip_end_at")
            )
            dip_start_at, dip_end_at = sanitize_dip_note_snapshot(
                note_at=at if time_in_payload else existing.get("at"),
                dip_start_at=snapshot_start,
                dip_end_at=snapshot_end,
            )
            clear_dip_window = dip_start_at is None and dip_end_at is None
        try:
            next_note = (
                None
                if note is None
                else _care_event_note_from_payload(str(existing.get("kind") or ""), note)
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if existing.get("kind") == CARE_EVENT_DIP_NOTE_KIND and next_note is not None and not next_note.strip():
            raise HTTPException(status_code=400, detail="note is required")
        feed_update: dict[str, object] = {}
        if existing.get("kind") == CARE_EVENT_FEED_KIND:
            try:
                start_at = _payload_feed_start(payload, existing.get("at"))
                ends_provided, ends_at = _payload_feed_end(payload)
                duration_provided = "duration_min" in payload
                next_end = ends_at if ends_provided else parse_feed_time(existing.get("ends_at"))
                next_duration = (
                    payload.get("duration_min")
                    if duration_provided
                    else existing.get("duration_min")
                )
                if ends_provided and ends_at is None and not duration_provided:
                    next_duration = None
                stored_end, stored_duration = _normalized_feed_times(
                    start_at=start_at,
                    ends_at=next_end,
                    duration_min=next_duration,
                )
                feed_update = {
                    "at": start_at.isoformat(),
                    "ends_at": stored_end,
                    "clear_ends_at": stored_end is None,
                    "duration_min": stored_duration,
                    "clear_duration": stored_duration is None,
                }
                if "method" in payload:
                    method = str(payload.get("method") or "").strip()
                    feed_update["method"] = method if method in ("", "bottle", "nursing", "solids") else ""
                if "amount_ml" in payload or "amount_oz" in payload:
                    amount_ml = parse_feed_amount_ml(payload)
                    feed_update["amount_ml"] = amount_ml
                    feed_update["clear_amount"] = amount_ml is None
                if "thickener_ml" in payload or "thickener_name" in payload:
                    thickener_ml = parse_thickener_ml(payload.get("thickener_ml"))
                    thickener_name = parse_thickener_name(payload.get("thickener_name"))
                    if thickener_ml is None and not thickener_name:
                        feed_update["clear_thickener"] = True
                    else:
                        feed_update["thickener_ml"] = thickener_ml
                        feed_update["thickener_name"] = thickener_name
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        try:
            event = await store.update_care_event(
                event_id,
                account_ids=ids,
                at=feed_update.get("at") if feed_update else (at if isinstance(at, str) and at else None),
                note=next_note,
                dip_start_at=dip_start_at if isinstance(dip_start_at, str) else None,
                dip_end_at=dip_end_at if isinstance(dip_end_at, str) else None,
                clear_dip_window=clear_dip_window,
                ends_at=feed_update.get("ends_at") if feed_update else None,
                clear_ends_at=bool(feed_update.get("clear_ends_at")),
                duration_min=feed_update.get("duration_min") if feed_update else None,  # type: ignore[arg-type]
                clear_duration=bool(feed_update.get("clear_duration")),
                method=feed_update.get("method") if "method" in feed_update else None,  # type: ignore[arg-type]
                amount_ml=feed_update.get("amount_ml") if "amount_ml" in feed_update else None,  # type: ignore[arg-type]
                clear_amount=bool(feed_update.get("clear_amount")),
                thickener_ml=feed_update.get("thickener_ml") if "thickener_ml" in feed_update else None,  # type: ignore[arg-type]
                thickener_name=feed_update.get("thickener_name") if "thickener_name" in feed_update else None,  # type: ignore[arg-type]
                clear_thickener=bool(feed_update.get("clear_thickener")),
            )
        except (ValueError, OverflowError) as exc:
            raise HTTPException(status_code=400, detail="Invalid timestamp") from exc
        if event is None:
            raise HTTPException(status_code=404, detail="Event not found")
        prefs = await _prefs_for(user, ids)
        relabel_feed_events([event], display_timezone(prefs))
        return {"event": event}

    @app.delete("/api/events/{event_id}")
    async def delete_care_event(
        event_id: int = Path(ge=1),
        user: dict = Depends(require_user),
    ):
        deleted = await store.delete_care_event(event_id, account_ids=await _scope(user, None))
        if not deleted:
            raise HTTPException(status_code=404, detail="Event not found")
        return {"ok": True}

    @app.get("/desktop/mini", response_class=HTMLResponse)
    async def desktop_mini(request: Request, return_to: str = Query(default="/", max_length=2048)):
        if await current_user(request) is None:
            return RedirectResponse("/login", status_code=303)
        # Only navigate back to a dashboard path on this same instance.
        try:
            target = urlsplit(return_to)
            valid = not target.scheme and not target.netloc and target.path in {"/", "/night", "/rhythms", "/data"}
            valid = valid and return_to.startswith("/") and not return_to.startswith("//")
        except ValueError:
            valid = False
        return HTMLResponse(mini_page(return_to if valid else "/"), headers={"Cache-Control": "no-store"})

    @app.get("/desktop/mini/player", response_class=HTMLResponse, include_in_schema=False)
    async def desktop_mini_player(request: Request):
        if await current_user(request) is None:
            return RedirectResponse("/login", status_code=303)
        # The desktop shell renders the player and uses the same signed-in origin.
        return HTMLResponse(
            '<!doctype html><meta charset="utf-8"><title>Owlet Dashboard</title><body></body>',
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/mini.css", include_in_schema=False)
    async def mini_css():
        return FileResponse(STATIC_DIR / "mini.css", media_type="text/css")

    @app.get("/mini.js", include_in_schema=False)
    async def mini_js():
        return FileResponse(STATIC_DIR / "mini.js", media_type="application/javascript")

    @app.get("/api/mini")
    async def mini_data(
        response: Response,
        account: int | None = Query(default=None, ge=1),
        device: str | None = Query(default=None, max_length=128),
        user: dict = Depends(require_user),
    ):
        response.headers["Cache-Control"] = "no-store"
        if account is None:
            accounts = await store.list_accounts(user_id=user["id"])
            if len(accounts) > 1:
                raise HTTPException(status_code=409, detail="Select an Owlet account first")
            chosen = accounts[0] if accounts else None
        else:
            try:
                chosen = await store.get_account(account, user_id=user["id"])
            except KeyError as exc:
                raise HTTPException(status_code=404, detail="Account not found") from exc
        if chosen is None or chosen.get("status") == "disconnected":
            return {"reading": None, "latest_notification": None, "poll_interval_seconds": 5}
        reading, notice = await store.mini_snapshot(int(chosen["id"]), device)
        return {
            "reading": {
                "device": reading.device_serial,
                "recorded_at": reading.recorded_at.isoformat(),
                "oxygen": reading.oxygen_saturation,
                "heart_rate": reading.heart_rate,
                "battery": reading.battery,
                "charging": reading.charging,
                "reporting": not is_offline_reading(reading) and (
                    reading.oxygen_saturation is not None or reading.heart_rate is not None
                ),
            } if reading else None,
            "latest_notification": notice,
            "poll_interval_seconds": int(chosen.get("poll_interval_seconds") or settings.poll_interval_seconds),
        }

    @app.get("/api/widget")
    async def widget(
        hours: int = Query(default=24, ge=1, le=24 * 30),
        device: str | None = Query(default=None),
        account: int | None = Query(default=None, ge=1),
        user: dict = Depends(require_user),
    ):
        return await _widget_payload(
            store, hours=hours, device=device, account_ids=await _scope(user, account)
        )

    @app.get("/share/{token}/api/widget")
    async def shared_widget(
        token: str = Path(min_length=SHARE_TOKEN_MIN_LENGTH),
        hours: int = Query(default=24, ge=1, le=24 * 30),
        device: str | None = Query(default=None),
        account: int | None = Query(default=None, ge=1),
    ):
        _require_share_token(token, settings)
        return await _widget_payload(
            store, hours=hours, device=device, account_ids=await _share_scope(account)
        )

    return app


async def _widget_payload(
    store: ReadingStore,
    hours: int = 24,
    device: str | None = None,
    account_ids: list[int] | None = None,
) -> dict[str, object]:
    readings = await store.get_analysis_readings(hours=hours, limit=100_000, device_serial=device, account_ids=account_ids)
    summary = await store.get_summary(hours=hours, device_serial=device, account_ids=account_ids)
    insights = build_insights(await store.exclude_challenge_readings(readings, account_ids=account_ids))
    # Fixed week-wide window: the unread badge and toast source must not
    # shrink with the caller's vitals window (the shell polls with hours=1).
    notifications = await store.get_notifications(
        hours=24 * 7,
        limit=1,
        offset=0,
        device_serial=device,
        account_ids=account_ids,
    )
    latest_reading = readings[-1].model_dump(mode="json", exclude={"raw"}) if readings else {}
    latest = latest_reading or insights.get("latest") or {}
    breathing = insights.get("breathing") or {}
    latest_notification = notifications["items"][0] if notifications["items"] else None
    return {
        "updated_at": latest.get("recorded_at") if isinstance(latest, dict) else None,
        "sock_reporting": bool(readings) and not is_offline_reading(readings[-1]),
        "window": summary["window"],
        "oxygen_now": latest.get("oxygen_saturation") if isinstance(latest, dict) else None,
        "oxygen_avg": summary["oxygen_saturation"]["avg"],
        "heart_rate": latest.get("heart_rate") if isinstance(latest, dict) else None,
        "trend": breathing.get("direction"),
        "trend_sentence": breathing.get("plain_language"),
        "battery": latest.get("battery") if isinstance(latest, dict) else None,
        "battery_minutes": latest.get("battery_minutes") if isinstance(latest, dict) else None,
        "charging": bool(latest.get("charging")) if isinstance(latest, dict) else False,
        "signal_strength": latest.get("signal_strength") if isinstance(latest, dict) else None,
        "notification_count": notifications["total"],
        "unread_notifications": notifications.get("unread_total", 0),
        "latest_notification": latest_notification,
    }


def _public_dashboard_preferences_patch(value: object) -> dict[str, object] | None:
    if not isinstance(value, dict):
        return None
    allowed: dict[str, object] = {}
    if isinstance(value.get("history_backfill_enabled"), bool):
        allowed["history_backfill_enabled"] = value["history_backfill_enabled"]
    chart_visibility = value.get("chart_visibility")
    if isinstance(chart_visibility, dict):
        allowed["chart_visibility"] = {
            str(key): bool(setting)
            for key, setting in chart_visibility.items()
            if str(key) in {"heartRate", "oxygen", "movement", "skinTemperature", "notifications", "o2Trailing30", "o2Baseline4h", "o2TrendSignal"}
            and isinstance(setting, bool)
        }
    chart_settings = value.get("chart_settings")
    if isinstance(chart_settings, dict):
        safe_settings: dict[str, object] = {}
        window_value = chart_settings.get("window")
        if str(window_value) in {"6", "12", "24", "72", "168", "720", "all"}:
            safe_settings["window"] = str(window_value)
        smoothing = chart_settings.get("smoothing")
        if str(smoothing) in {"raw", "5", "15", "30", "60", "240"}:
            safe_settings["smoothing"] = str(smoothing)
        layout_value = chart_settings.get("layout")
        if str(layout_value) in {"combined", "split"}:
            safe_settings["layout"] = str(layout_value)
        for key in ("challenge_bands", "sleep_highlight", "sleep_ballpark"):
            if isinstance(chart_settings.get(key), bool):
                safe_settings[key] = bool(chart_settings[key])
        allowed["chart_settings"] = safe_settings
    theme_value = value.get("theme")
    if str(theme_value) in {"auto", "light", "dark"}:
        allowed["theme"] = str(theme_value)
    if str(value.get("movement_source")) in {"raw", "bucket"}:
        allowed["movement_source"] = str(value.get("movement_source"))
    if str(value.get("o2_display")) in {"raw", "smoothed"}:
        allowed["o2_display"] = str(value.get("o2_display"))
    if isinstance(value.get("feed_tracking"), bool):
        allowed["feed_tracking"] = bool(value.get("feed_tracking"))
    baby_name = value.get("baby_name")
    if isinstance(baby_name, str):
        allowed["baby_name"] = baby_name.strip()[:40]
    if str(value.get("baby_pronouns")) in {"she", "he", "they"}:
        allowed["baby_pronouns"] = str(value.get("baby_pronouns"))
    if "birth_date" in value:
        raw_birth = value.get("birth_date")
        if raw_birth in (None, ""):
            allowed["birth_date"] = None
        else:
            birth = _valid_birth_date(raw_birth)
            if birth is not None:
                allowed["birth_date"] = birth
    if "o2_alert_threshold" in value:
        raw_threshold = value.get("o2_alert_threshold")
        if raw_threshold in (None, 0, "", "0"):
            allowed["o2_alert_threshold"] = None
        elif isinstance(raw_threshold, (int, float)) and 80 <= int(raw_threshold) <= 95:
            allowed["o2_alert_threshold"] = int(raw_threshold)
    # Two-tier oxygen colouring. Each bound is validated on its own; the
    # ordering rule (critical strictly below warn) is applied when the pair is
    # resolved, so saving one half of the pair can never wedge the other.
    for key in ("o2_warn_threshold", "o2_critical_threshold"):
        if key in value:
            raw_bound = value.get(key)
            if raw_bound in (None, ""):
                allowed[key] = None
            elif (
                isinstance(raw_bound, (int, float))
                and O2_THRESHOLD_MIN <= int(raw_bound) <= O2_THRESHOLD_MAX
            ):
                allowed[key] = int(raw_bound)
    for key in ("night_start", "night_end"):
        if key in value:
            clock = _valid_clock(value.get(key))
            if clock is not None:
                allowed[key] = clock
    if "readiness_report_time" in value:
        raw_time = value.get("readiness_report_time")
        if raw_time in (None, ""):
            allowed["readiness_report_time"] = None
        else:
            clock = _valid_clock(raw_time)
            if clock is not None:
                allowed["readiness_report_time"] = clock
    if "tz_offset_minutes" in value:
        raw_offset = value.get("tz_offset_minutes")
        if isinstance(raw_offset, (int, float)) and -840 <= int(raw_offset) <= 840:
            allowed["tz_offset_minutes"] = int(raw_offset)
    if isinstance(value.get("dip_note_push_enabled"), bool):
        allowed["dip_note_push_enabled"] = bool(value.get("dip_note_push_enabled"))
    if "dip_note_min_duration_seconds" in value:
        raw_duration = value.get("dip_note_min_duration_seconds")
        if (
            isinstance(raw_duration, (int, float))
            and DIP_NOTE_MIN_DURATION_MIN_SECONDS
            <= int(raw_duration)
            <= DIP_NOTE_MIN_DURATION_MAX_SECONDS
        ):
            allowed["dip_note_min_duration_seconds"] = int(raw_duration)
    if "dip_note_cooldown_seconds" in value:
        raw_cooldown = value.get("dip_note_cooldown_seconds")
        if (
            isinstance(raw_cooldown, (int, float))
            and DIP_NOTE_COOLDOWN_MIN_SECONDS
            <= int(raw_cooldown)
            <= DIP_NOTE_COOLDOWN_MAX_SECONDS
        ):
            allowed["dip_note_cooldown_seconds"] = int(raw_cooldown)
    if "timezone" in value:
        raw_tz = value.get("timezone")
        if raw_tz in (None, "", "auto"):
            allowed["timezone"] = None
        elif zoneinfo_from_name(raw_tz) is not None:
            allowed["timezone"] = raw_tz.strip()
    if BROWSER_TIMEZONE_PREF in value:
        raw_browser = value.get(BROWSER_TIMEZONE_PREF)
        if raw_browser in (None, ""):
            allowed[BROWSER_TIMEZONE_PREF] = None
        elif zoneinfo_from_name(raw_browser) is not None:
            allowed[BROWSER_TIMEZONE_PREF] = str(raw_browser).strip()
    return allowed


def _valid_clock(value: object) -> str | None:
    """Accept 'HH:MM' 24-hour strings and nothing else."""
    if not isinstance(value, str) or len(value) != 5 or value[2] != ":":
        return None
    try:
        hour, minute = int(value[:2]), int(value[3:])
    except ValueError:
        return None
    if 0 <= hour <= 23 and 0 <= minute <= 59:
        return f"{hour:02d}:{minute:02d}"
    return None


def _valid_birth_date(value: object) -> str | None:
    """Accept an ISO 'YYYY-MM-DD' date that isn't in the future or absurdly old."""
    if not isinstance(value, str):
        return None
    try:
        birth = date.fromisoformat(value)
    except ValueError:
        return None
    today = datetime.now(timezone.utc).date()
    if birth > today or birth < today - timedelta(days=366 * 6):
        return None
    return birth.isoformat()


def _public_account(account: dict[str, object]) -> dict[str, object]:
    prefs = account.get("dashboard_preferences")
    prefs = prefs if isinstance(prefs, dict) else {}
    return {
        "id": account.get("id"),
        "email": account.get("email"),
        "region": account.get("region"),
        "display_name": account.get("display_name"),
        "status": account.get("status"),
        "poll_interval_seconds": account.get("poll_interval_seconds"),
        "dashboard_preferences": effective_preferences(prefs),
        "baby_overrides": [key for key in BABY_FIELDS if key in prefs],
        "last_validated_at": account.get("last_validated_at"),
        "created_at": account.get("created_at"),
        "updated_at": account.get("updated_at"),
        "has_refresh_token": bool(account.get("refresh_token")),
        "has_api_token": bool(account.get("api_token")),
    }


def _require_share_token(token: str, settings: Settings) -> None:
    expected = settings.owlet_share_token or ""
    if not expected or not secrets.compare_digest(token, expected):
        raise HTTPException(status_code=404)


def _share_path_is_authorized(path: str, token: str | None) -> bool:
    if not token or not path.startswith("/share/"):
        return False
    candidate = path.removeprefix("/share/").split("/", 1)[0]
    return bool(candidate) and secrets.compare_digest(candidate, token)


app = create_app()
