import json
from pathlib import Path
from typing import Any

import pytest

from equity_risk_engine.api.contracts import API_RESOURCES
from equity_risk_engine.api.dashboard import (
    CSRF_PLACEHOLDER,
    DashboardAsset,
    DashboardAssetBundle,
    DashboardAssetError,
    load_dashboard_asset_bundle,
)
from equity_risk_engine.api.runtime import (
    CONTENT_SECURITY_POLICY,
    LoopbackSecurityContext,
    create_loopback_app,
)
from tests.unit.api.test_m2_007_loopback_runtime import LocalAsgiClient
from tests.unit.m2_007_support import application_service

CSRF_VALUE = "synthetic-m2-008-csrf-value-0001"
INDEX_TEMPLATE = f"""<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8">
    <meta name="equity-risk-csrf" content="{CSRF_PLACEHOLDER}">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <link rel="stylesheet" href="/assets/app.css">
    <title>Equity Risk Engine</title>
    <script type="module" src="/assets/app.js"></script>
  </head>
  <body><div id="root"></div></body>
</html>
"""


def _bundle() -> DashboardAssetBundle:
    return DashboardAssetBundle(
        INDEX_TEMPLATE,
        {
            "app.css": DashboardAsset("app.css", b"body { color: #102a43; }"),
            "app.js": DashboardAsset("app.js", b"document.documentElement.dataset.ready='1';"),
        },
    )


def test_bundle_is_immutable_bounded_and_escapes_the_single_bootstrap_value() -> None:
    bundle = _bundle()
    rendered = bundle.render_index('x" onload="synthetic')
    assert CSRF_PLACEHOLDER.encode() not in rendered
    assert b"x&quot; onload=&quot;synthetic" in rendered
    assert b'x" onload="synthetic' not in rendered
    assert bundle.read_asset("app.js") == DashboardAsset(
        "app.js",
        b"document.documentElement.dataset.ready='1';",
    )
    assert bundle.read_asset("../app.js") is None
    with pytest.raises(TypeError):
        bundle.assets["new.js"] = DashboardAsset("new.js", b"export {}")  # type: ignore[index]


@pytest.mark.parametrize(
    "index",
    [
        INDEX_TEMPLATE.replace(CSRF_PLACEHOLDER, "missing"),
        INDEX_TEMPLATE.replace(
            '<script type="module" src="/assets/app.js"></script>',
            "<script>window.bad = true</script>",
        ),
        INDEX_TEMPLATE.replace("/assets/app.js", "https://example.invalid/app.js"),
        INDEX_TEMPLATE.replace("<body>", '<body onload="window.bad = true">'),
        INDEX_TEMPLATE.replace('<div id="root">', '<div id="root" onclick="window.bad()">'),
        INDEX_TEMPLATE.replace("/assets/app.js", "data:text/javascript,window.bad=true"),
        INDEX_TEMPLATE.replace("/assets/app.css", "data:text/css,body%7Bdisplay:none%7D"),
        INDEX_TEMPLATE.replace("/assets/app.js", "app.js"),
        INDEX_TEMPLATE.replace("/assets/app.css", "/styles/app.css"),
        INDEX_TEMPLATE.replace("/assets/app.js", "/assets/../app.js"),
        INDEX_TEMPLATE.replace("/assets/app.js", "/assets/app.css"),
        INDEX_TEMPLATE.replace("/assets/app.css", "/assets/app.js"),
    ],
)
def test_bundle_rejects_unsafe_bootstrap_markup_and_runtime_references(index: str) -> None:
    with pytest.raises(DashboardAssetError):
        DashboardAssetBundle(
            index,
            {
                "app.css": DashboardAsset("app.css", b"body{}"),
                "app.js": DashboardAsset("app.js", b"export {}"),
            },
        )


def test_bundle_rejects_source_maps() -> None:
    with pytest.raises(DashboardAssetError):
        DashboardAsset("app.js", b"//# sourceMappingURL=app.js.map")


def test_directory_loader_rejects_symlinks_and_unexpected_root_files(tmp_path: Path) -> None:
    bundle_root = tmp_path / "dist"
    assets = bundle_root / "assets"
    assets.mkdir(parents=True)
    (bundle_root / "index.html").write_text(INDEX_TEMPLATE, encoding="utf-8")
    (assets / "app.css").write_bytes(b"body{}")
    (assets / "app.js").write_bytes(b"export {}")
    loaded = load_dashboard_asset_bundle(bundle_root)
    assert set(loaded.assets) == {"app.css", "app.js"}

    (bundle_root / "unexpected.txt").write_text("not part of the bundle", encoding="utf-8")
    with pytest.raises(DashboardAssetError):
        load_dashboard_asset_bundle(bundle_root)

    (bundle_root / "unexpected.txt").unlink()
    (assets / "linked.js").symlink_to(assets / "app.js")
    with pytest.raises(DashboardAssetError):
        load_dashboard_asset_bundle(bundle_root)


def test_loopback_root_serves_bootstrap_and_assets_outside_openapi(
    m1_007_fixture: dict[str, Any],
) -> None:
    app = create_loopback_app(
        application_service(m1_007_fixture),
        security_context=LoopbackSecurityContext(CSRF_VALUE),
        dashboard_assets=_bundle(),
    )
    client = LocalAsgiClient(app)

    index = client.get("/")
    assert index.status_code == 200
    assert index.headers["content-security-policy"] == CONTENT_SECURITY_POLICY
    assert index.headers["cache-control"] == "no-store"
    assert f'content="{CSRF_VALUE}"' in index.text
    assert CSRF_PLACEHOLDER not in index.text
    asset = client.get("/assets/app.js")
    assert asset.status_code == 200
    assert asset.headers["content-type"].startswith("text/javascript")
    assert asset.content == b"document.documentElement.dataset.ready='1';"
    missing = client.get("/assets/missing.js")
    assert missing.status_code == 404
    assert missing.json()["error_code"] == "API_RESOURCE_NOT_FOUND"

    expected = {(resource.path, resource.method.value.lower()) for resource in API_RESOURCES}
    observed = {
        (path, method)
        for path, operations in app.openapi()["paths"].items()
        for method in operations
    }
    assert observed == expected
    assert CSRF_VALUE not in json.dumps(app.openapi(), sort_keys=True)


def test_dashboard_is_explicitly_absent_without_a_bundle(
    m1_007_fixture: dict[str, Any],
) -> None:
    app = create_loopback_app(application_service(m1_007_fixture))
    response = LocalAsgiClient(app).get("/")
    assert response.status_code == 404
    assert response.json()["schema_version"] == "LOCAL_API_ERROR_V1"
