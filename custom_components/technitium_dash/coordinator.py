"""DataUpdateCoordinator for the Technitium Cluster integration."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HassJob, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, HomeAssistantError
from homeassistant.helpers.event import async_call_later, async_track_point_in_utc_time
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    TechnitiumDashAuthError,
    TechnitiumDashClient,
    TechnitiumDashConnectionError,
    TechnitiumDashError,
)
from .const import CONF_SCAN_INTERVAL, DEFAULT_PAUSE_MINUTES, DEFAULT_SCAN_INTERVAL, DOMAIN

_LOGGER = logging.getLogger(__name__)

# A pause or resume is written to the primary and reaches the other nodes some
# seconds later, so the refresh right after the write can still see the old state.
SETTLE_REFRESH_DELAYS = (12, 25)
# A pause ends on each node by itself; look again just after it should have.
PAUSE_END_GRACE = timedelta(seconds=3)
PAUSE_END_RETRY = timedelta(seconds=5)
PAUSE_END_GIVE_UP = timedelta(minutes=2)

type TechnitiumDashConfigEntry = ConfigEntry[TechnitiumDashCoordinator]


def node_short(node: dict[str, Any]) -> str:
    """Return the short (first-label) node name used in identifiers."""
    short = node.get("short") or str(node.get("name") or "").split(".")[0]
    return str(short).lower()


class TechnitiumDashCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Polls the add-on's api/summary."""

    config_entry: TechnitiumDashConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: TechnitiumDashConfigEntry,
        client: TechnitiumDashClient,
    ) -> None:
        """Initialise the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=timedelta(
                seconds=entry.options.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
            ),
        )
        self.client = client
        # Set (and restored after restarts) by the Blocking pause length slider.
        self.pause_minutes: int = DEFAULT_PAUSE_MINUTES
        self._settle_unsubs: list[CALLBACK_TYPE] = []
        self._pause_end_unsub: CALLBACK_TYPE | None = None

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            data = await self.client.summary()
            self._schedule_pause_end_refresh(data)
            return data
        except TechnitiumDashAuthError as err:
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="invalid_auth"
            ) from err
        except TechnitiumDashConnectionError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="update_failed",
                translation_placeholders={"error": str(err)},
            ) from err

    # ----- extra refreshes around blocking changes -----

    async def _async_extra_refresh(self, _now: datetime) -> None:
        await self.async_request_refresh()

    def _extra_refresh_job(self, name: str) -> HassJob:
        return HassJob(self._async_extra_refresh, name, cancel_on_shutdown=True)

    @callback
    def _schedule_settle_refreshes(self) -> None:
        """Refresh again while a blocking change is still reaching the other nodes."""
        self._cancel_settle_refreshes()
        self._settle_unsubs = [
            async_call_later(self.hass, delay, self._extra_refresh_job("technitium_dash settle"))
            for delay in SETTLE_REFRESH_DELAYS
        ]

    @callback
    def _cancel_settle_refreshes(self) -> None:
        for unsub in self._settle_unsubs:
            unsub()
        self._settle_unsubs = []

    @callback
    def _schedule_pause_end_refresh(self, data: dict[str, Any]) -> None:
        """Refresh just after the earliest running pause ends.

        Otherwise the blocking entities keep saying "paused" until the next
        regular poll, minutes after Technitium turned blocking back on.
        """
        if self._pause_end_unsub:
            self._pause_end_unsub()
            self._pause_end_unsub = None
        now = dt_util.utcnow()
        due: datetime | None = None
        for node in data.get("nodes") or []:
            blocking = node.get("blocking") if isinstance(node, dict) else None
            if not isinstance(blocking, dict) or blocking.get("enabled") is not False:
                continue
            till = dt_util.parse_datetime(str(blocking.get("pausedUntil") or ""))
            if till is None:
                continue  # switched off in Technitium's settings, not a timed pause
            if till.tzinfo is None:
                till = till.replace(tzinfo=UTC)
            if till > now:
                when = till + PAUSE_END_GRACE
            elif now - till < PAUSE_END_GIVE_UP:
                when = now + PAUSE_END_RETRY  # ended, but the node doesn't say so yet
            else:
                continue
            due = when if due is None else min(due, when)
        if due is not None:
            self._pause_end_unsub = async_track_point_in_utc_time(
                self.hass, self._extra_refresh_job("technitium_dash pause end"), due
            )

    async def async_shutdown(self) -> None:
        """Cancel the extra refreshes along with the regular one."""
        self._cancel_settle_refreshes()
        if self._pause_end_unsub:
            self._pause_end_unsub()
            self._pause_end_unsub = None
        await super().async_shutdown()

    # ----- helpers over the latest summary -----

    @property
    def nodes(self) -> dict[str, dict[str, Any]]:
        """Nodes of the latest summary, keyed by short name."""
        if not self.data:
            return {}
        return {
            node_short(n): n
            for n in self.data.get("nodes") or []
            if isinstance(n, dict) and (n.get("short") or n.get("name"))
        }

    def resolve_nodes(self, node: str | None) -> list[dict[str, Any]]:
        """Nodes to act on: all of them, or the one matching a short/full name.

        Returns [] when `node` is given but unknown.
        """
        nodes = self.nodes
        if not node:
            return list(nodes.values())
        wanted = node.strip().lower().rstrip(".")
        return [
            n for short, n in nodes.items() if wanted in (short, str(n.get("name") or "").lower())
        ]

    async def async_write_cluster(self, path: str, payload: dict[str, Any]) -> None:
        """POST tapi/<path> once to the primary; Technitium relays it to every node."""
        try:
            resp = await self.client.write(path, payload)
        except TechnitiumDashAuthError:
            msg = "add-on rejected the API key"
        except TechnitiumDashError as err:
            msg = str(err)
        else:
            if resp.get("status") == "ok":
                if path.startswith("settings/"):
                    self._schedule_settle_refreshes()
                return
            msg = resp.get("errorMessage") or resp.get("status") or "unknown error"
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="cluster_write_failed",
            translation_placeholders={"action": path, "error": msg},
        )

    async def async_write_nodes(
        self, path: str, nodes: list[dict[str, Any]], payload: dict[str, Any]
    ) -> None:
        """POST tapi/<path> once per node; raise listing every node that failed."""

        async def _one(node: dict[str, Any]) -> str | None:
            name = node.get("name") or node_short(node)
            try:
                resp = await self.client.write(path, {**payload, "node": name})
            except TechnitiumDashAuthError:
                return f"{node_short(node)}: add-on rejected the API key"
            except TechnitiumDashError as err:
                return f"{node_short(node)}: {err}"
            if resp.get("status") == "ok":
                return None
            msg = resp.get("errorMessage") or resp.get("status") or "unknown error"
            return f"{node_short(node)}: {msg}"

        results = await asyncio.gather(*(_one(n) for n in nodes))
        failures = [r for r in results if r]
        if failures:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="node_write_failed",
                translation_placeholders={
                    "action": path,
                    "failed": str(len(failures)),
                    "total": str(len(nodes)),
                    "errors": "; ".join(failures),
                },
            )
