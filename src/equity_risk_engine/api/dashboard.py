"""Bounded immutable assets for the D116 local dashboard bootstrap."""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from html import escape
from html.parser import HTMLParser
from pathlib import Path
from types import MappingProxyType
from typing import Final

CSRF_META_NAME: Final = "equity-risk-csrf"
CSRF_PLACEHOLDER: Final = "__EQUITY_RISK_CSRF_TOKEN__"
MAX_DASHBOARD_INDEX_BYTES: Final = 256 * 1024
MAX_DASHBOARD_ASSET_BYTES: Final = 4 * 1024 * 1024
MAX_DASHBOARD_BUNDLE_BYTES: Final = 16 * 1024 * 1024
MAX_DASHBOARD_ASSETS: Final = 64

_ASSET_NAME_PATTERN: Final[re.Pattern[str]] = re.compile(
    r"^[A-Za-z0-9][A-Za-z0-9._-]{0,199}\.(?:css|js|svg|woff2)$",
    re.ASCII,
)
_MEDIA_TYPES: Final[dict[str, str]] = {
    ".css": "text/css",
    ".js": "text/javascript",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
}
_REMOTE_PREFIXES: Final = ("http://", "https://", "//")


class DashboardAssetError(ValueError):
    """Stable launch-time failure for an unsafe or incomplete dashboard bundle."""


class _IndexInspector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.csrf_meta_count = 0
        self.inline_executable = False
        self.remote_runtime = False
        self.asset_references: set[str] = set()
        self._inside_script_without_source = False

    def handle_starttag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        if any(name.lower().startswith("on") for name, _ in attrs):
            self.inline_executable = True
        values = dict(attrs)
        if "style" in values or tag == "style":
            self.inline_executable = True
        if tag == "script":
            source = values.get("src")
            if source is None:
                self.inline_executable = True
                self._inside_script_without_source = True
            else:
                self._record_runtime_reference(source, allowed_suffixes=(".js",))
        elif tag == "link":
            relation = (values.get("rel") or "").lower().split()
            allowed_suffixes = (".css",) if "stylesheet" in relation else None
            self._record_runtime_reference(
                values.get("href"),
                allowed_suffixes=allowed_suffixes,
            )
        elif tag in {"img", "source", "video", "audio", "iframe"}:
            self._record_runtime_reference(values.get("src"))
        elif tag == "meta" and values.get("name") == CSRF_META_NAME:
            if values.get("content") == CSRF_PLACEHOLDER:
                self.csrf_meta_count += 1

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self._inside_script_without_source = False

    def handle_data(self, data: str) -> None:
        if self._inside_script_without_source and data.strip():
            self.inline_executable = True

    def _record_runtime_reference(
        self,
        value: str | None,
        *,
        allowed_suffixes: tuple[str, ...] | None = None,
    ) -> None:
        if value is None:
            return
        if value.startswith(_REMOTE_PREFIXES):
            self.remote_runtime = True
        elif value.startswith("/assets/"):
            name = value.removeprefix("/assets/")
            if _ASSET_NAME_PATTERN.fullmatch(name) is None or (
                allowed_suffixes is not None and Path(name).suffix not in allowed_suffixes
            ):
                self.inline_executable = True
            else:
                self.asset_references.add(name)
        else:
            self.inline_executable = True


@dataclass(frozen=True, slots=True, init=False)
class DashboardAsset:
    """One already-built same-origin asset held in memory for exact serving."""

    name: str
    body: bytes
    media_type: str

    def __init__(self, name: object, body: object) -> None:
        if type(name) is not str or _ASSET_NAME_PATTERN.fullmatch(name) is None:
            raise DashboardAssetError("dashboard asset name is invalid")
        if type(body) is not bytes or not body or len(body) > MAX_DASHBOARD_ASSET_BYTES:
            raise DashboardAssetError("dashboard asset body is invalid")
        suffix = Path(name).suffix
        media_type = _MEDIA_TYPES.get(suffix)
        if media_type is None or name.endswith(".map") or b"sourceMappingURL=" in body:
            raise DashboardAssetError("dashboard asset type is invalid")
        object.__setattr__(self, "name", name)
        object.__setattr__(self, "body", body)
        object.__setattr__(self, "media_type", media_type)


@dataclass(frozen=True, slots=True, init=False)
class DashboardAssetBundle:
    """Validated index template plus a closed immutable set of built assets."""

    index_template: str
    assets: Mapping[str, DashboardAsset]

    def __init__(self, index_template: object, assets: object) -> None:
        if type(index_template) is not str:
            raise DashboardAssetError("dashboard index is invalid")
        try:
            encoded_index = index_template.encode("utf-8")
        except UnicodeEncodeError:
            raise DashboardAssetError("dashboard index is invalid") from None
        if (
            not encoded_index
            or len(encoded_index) > MAX_DASHBOARD_INDEX_BYTES
            or index_template.count(CSRF_PLACEHOLDER) != 1
        ):
            raise DashboardAssetError("dashboard index is invalid")
        if not isinstance(assets, Mapping):
            raise DashboardAssetError("dashboard asset collection is invalid")
        raw_assets = dict(assets)
        if not 1 <= len(raw_assets) <= MAX_DASHBOARD_ASSETS:
            raise DashboardAssetError("dashboard asset collection is invalid")
        checked: dict[str, DashboardAsset] = {}
        for key, value in raw_assets.items():
            if type(key) is not str or type(value) is not DashboardAsset or key != value.name:
                raise DashboardAssetError("dashboard asset collection is invalid")
            checked[key] = value
        if len(encoded_index) + sum(len(value.body) for value in checked.values()) > (
            MAX_DASHBOARD_BUNDLE_BYTES
        ):
            raise DashboardAssetError("dashboard bundle is too large")

        inspector = _IndexInspector()
        try:
            inspector.feed(index_template)
            inspector.close()
        except (ValueError, RecursionError):
            raise DashboardAssetError("dashboard index is malformed") from None
        if (
            inspector.csrf_meta_count != 1
            or inspector.inline_executable
            or inspector.remote_runtime
            or not inspector.asset_references
            or not inspector.asset_references.issubset(checked)
        ):
            raise DashboardAssetError("dashboard index violates the bootstrap contract")

        object.__setattr__(self, "index_template", index_template)
        object.__setattr__(self, "assets", MappingProxyType(checked))

    def render_index(self, csrf_token: object) -> bytes:
        if type(csrf_token) is not str:
            raise DashboardAssetError("dashboard CSRF bootstrap is invalid")
        escaped = escape(csrf_token, quote=True)
        return self.index_template.replace(CSRF_PLACEHOLDER, escaped).encode("utf-8")

    def read_asset(self, name: object) -> DashboardAsset | None:
        if type(name) is not str or _ASSET_NAME_PATTERN.fullmatch(name) is None:
            return None
        return self.assets.get(name)


def load_dashboard_asset_bundle(directory: Path) -> DashboardAssetBundle:
    """Load one already-built Vite bundle without following symlinks or extra paths."""

    if not isinstance(directory, Path) or not directory.is_absolute():
        raise DashboardAssetError("dashboard bundle directory is invalid")
    if not directory.is_dir() or directory.is_symlink():
        raise DashboardAssetError("dashboard bundle directory is invalid")
    entries = {entry.name: entry for entry in directory.iterdir()}
    if set(entries) != {"assets", "index.html"}:
        raise DashboardAssetError("dashboard bundle root is invalid")
    index_path = entries["index.html"]
    assets_path = entries["assets"]
    if (
        not index_path.is_file()
        or index_path.is_symlink()
        or not assets_path.is_dir()
        or assets_path.is_symlink()
    ):
        raise DashboardAssetError("dashboard bundle root is invalid")
    try:
        index_template = index_path.read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        raise DashboardAssetError("dashboard index cannot be read") from None
    loaded: dict[str, DashboardAsset] = {}
    for path in assets_path.iterdir():
        if not path.is_file() or path.is_symlink():
            raise DashboardAssetError("dashboard asset path is invalid")
        try:
            loaded[path.name] = DashboardAsset(path.name, path.read_bytes())
        except OSError:
            raise DashboardAssetError("dashboard asset cannot be read") from None
    return DashboardAssetBundle(index_template, loaded)


__all__ = [
    "CSRF_META_NAME",
    "CSRF_PLACEHOLDER",
    "MAX_DASHBOARD_ASSET_BYTES",
    "MAX_DASHBOARD_ASSETS",
    "MAX_DASHBOARD_BUNDLE_BYTES",
    "MAX_DASHBOARD_INDEX_BYTES",
    "DashboardAsset",
    "DashboardAssetBundle",
    "DashboardAssetError",
    "load_dashboard_asset_bundle",
]
