"""Install, uninstall, and launch lifecycle for the optional `thebees-live` web addon."""

from __future__ import annotations

import shutil
import sys

from thebees import office_addon, selfupdate, spawn

PACKAGE_NAME = "thebees-live"
MODULE_NAME = "thebees_live"
SUBDIR = "apps/live"


def is_installed() -> bool:
    """Return True when the optional `thebees_live` package is importable."""
    return office_addon._is_module_installed(MODULE_NAME)


def resolve_source(info: selfupdate.InstallInfo) -> tuple[str, bool]:
    """Resolve the install target and editable flag for `apps/live`."""
    return office_addon.resolve_source(info, subdir=SUBDIR)


def install_command(info: selfupdate.InstallInfo, *, which=shutil.which, has_pip=None) -> list[str]:
    """Build the argv to install `thebees-live` into the active Python environment."""
    return office_addon.install_command(
        info, which=which, has_pip=has_pip, subdir=SUBDIR, package_name=PACKAGE_NAME,
    )


def uninstall_command(info: selfupdate.InstallInfo, *, which=shutil.which, has_pip=None) -> list[str]:
    """Build the argv to uninstall `thebees-live` from the active Python environment."""
    return office_addon.uninstall_command(
        info, which=which, has_pip=has_pip, package_name=PACKAGE_NAME,
    )


def install_addon() -> int:
    return office_addon._install_package(package_name=PACKAGE_NAME, subdir=SUBDIR, label="live")


def uninstall_addon() -> int:
    return office_addon._uninstall_package(
        package_name=PACKAGE_NAME, module_name=MODULE_NAME, label="live",
    )


def run_live_command(args) -> int:
    """Dispatch `thebees live [install|uninstall]`."""
    if (refused := spawn.refuse_if_worker("live")) is not None:
        return refused

    action = getattr(args, "live_action", None)
    if action == "install":
        return install_addon()
    if action == "uninstall":
        return uninstall_addon()

    if not is_installed():
        rc = install_addon()
        if rc != 0:
            return rc

    try:
        from thebees_live import server as live_server
    except ModuleNotFoundError:
        sys.stderr.write(
            "thebees live: addon install completed, but `thebees_live` is not importable in this interpreter.\n"
        )
        return 1
    return live_server.run_live(args)
