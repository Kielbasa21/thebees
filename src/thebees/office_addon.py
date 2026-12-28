"""Install, uninstall, and launch lifecycle for the optional `thebees-office` 3D addon."""

from __future__ import annotations

import importlib
import importlib.util
import os
import shutil
import site
import subprocess
import sys
import sysconfig

from thebees import selfupdate, spawn

PACKAGE_NAME = "thebees-office"
MODULE_NAME = "thebees_office"
DEFAULT_REPO_URL = "https://github.com/STRML/thebees.git"
INSTALL_TIMEOUT = 300


def _is_module_installed(module_name: str) -> bool:
    importlib.invalidate_caches()
    return importlib.util.find_spec(module_name) is not None


def is_installed() -> bool:
    """Return True when the optional `thebees_office` package is importable."""
    return _is_module_installed(MODULE_NAME)


def _refresh_editable_paths() -> None:
    """Process any newly written `.pth` files (such as editable installs) in the active interpreter."""
    candidates: list[str] = []
    try:
        candidates.extend(site.getsitepackages())
    except AttributeError:
        pass
    try:
        user_site = site.getusersitepackages()
        if user_site:
            candidates.append(user_site)
    except AttributeError:
        pass
    for key in ("purelib", "platlib"):
        path = sysconfig.get_path(key)
        if path:
            candidates.append(path)
    seen: set[str] = set()
    for path in candidates:
        if path and path not in seen and os.path.isdir(path):
            seen.add(path)
            site.addsitedir(path)
    importlib.invalidate_caches()


def resolve_source(info: selfupdate.InstallInfo, *, subdir: str = "apps/office") -> tuple[str, bool]:
    """Resolve the install target and editable flag for an addon under `apps/`."""
    parts = subdir.split("/")
    if info.mode == "local" and info.repo:
        candidate = os.path.join(os.path.abspath(info.repo), *parts)
        if os.path.isfile(os.path.join(candidate, "pyproject.toml")):
            return candidate, bool(info.editable)
    if info.mode == "vcs" and info.vcs_url:
        if "#" in info.vcs_url or "?" in info.vcs_url:
            raise ValueError(f"unsupported VCS URL with fragment or query: {info.vcs_url!r}")
        return f"{selfupdate._vcs_target(info)}#subdirectory={subdir}", False
    return f"git+{DEFAULT_REPO_URL}#subdirectory={subdir}", False


def _use_uv(
    info: selfupdate.InstallInfo,
    *,
    which=shutil.which,
    has_pip=None,
    package_name: str = PACKAGE_NAME,
) -> str | None:
    uv_bin = which("uv")
    if (info.uv_tool or info.installer == "uv") and uv_bin:
        return uv_bin
    pip_available = selfupdate._has_pip_module() if has_pip is None else has_pip
    if pip_available:
        return None
    if uv_bin:
        return uv_bin
    raise ValueError(f"neither `uv` nor `pip` is available to manage {package_name}")


def _safe_pip_prefix(python_exe: str) -> list[str]:
    cmd = [python_exe]
    if sys.version_info >= (3, 11):
        cmd.append("-P")
    cmd.extend(["-m", "pip"])
    return cmd


def install_command(
    info: selfupdate.InstallInfo,
    *,
    which=shutil.which,
    has_pip=None,
    subdir: str = "apps/office",
    package_name: str = PACKAGE_NAME,
) -> list[str]:
    """Build the argv to install an optional addon into the active Python environment."""
    target, editable = resolve_source(info, subdir=subdir)
    editable_flag = ["-e"] if editable else []
    uv_bin = _use_uv(info, which=which, has_pip=has_pip, package_name=package_name)
    if uv_bin:
        return [
            uv_bin, "pip", "install",
            "--python", info.python_exe,
            "--no-deps",
            *editable_flag, target,
        ]
    return [*_safe_pip_prefix(info.python_exe), "install", "--no-deps", *editable_flag, target]


def uninstall_command(
    info: selfupdate.InstallInfo,
    *,
    which=shutil.which,
    has_pip=None,
    package_name: str = PACKAGE_NAME,
) -> list[str]:
    """Build the argv to uninstall an optional addon from the active Python environment."""
    uv_bin = _use_uv(info, which=which, has_pip=has_pip, package_name=package_name)
    if uv_bin:
        return [uv_bin, "pip", "uninstall", "--python", info.python_exe, package_name]
    return [*_safe_pip_prefix(info.python_exe), "uninstall", "-y", package_name]


def _run_installer(argv: list[str], *, python_exe: str) -> subprocess.CompletedProcess:
    env = selfupdate._git_env()
    env["PYTHONSAFEPATH"] = "1"
    safe_cwd = os.path.dirname(os.path.abspath(python_exe)) or "/"
    return subprocess.run(
        argv,
        cwd=safe_cwd,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=INSTALL_TIMEOUT,
        check=False,
        env=env,
    )


def _install_package(*, package_name: str, subdir: str, label: str) -> int:
    info = selfupdate.detect_install()
    try:
        argv = install_command(info, subdir=subdir, package_name=package_name)
        target, _ = resolve_source(info, subdir=subdir)
    except ValueError as exc:
        sys.stderr.write(f"thebees {label} install: {exc}\n")
        return 2
    print(f"thebees {label}: installing optional addon from {target}...")
    try:
        proc = _run_installer(argv, python_exe=info.python_exe)
    except (OSError, subprocess.TimeoutExpired) as exc:
        sys.stderr.write(f"thebees {label} install: failed: {exc}\n")
        return 1
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
        sys.stderr.write(f"thebees {label} install: failed:\n{detail}\n")
        return 1
    _refresh_editable_paths()
    print(f"thebees {label}: installed.")
    return 0


def _uninstall_package(*, package_name: str, module_name: str, label: str) -> int:
    if not _is_module_installed(module_name):
        print(f"thebees {label}: optional addon is not installed.")
        return 0
    info = selfupdate.detect_install()
    try:
        argv = uninstall_command(info, package_name=package_name)
    except ValueError as exc:
        sys.stderr.write(f"thebees {label} uninstall: {exc}\n")
        return 2
    try:
        proc = _run_installer(argv, python_exe=info.python_exe)
    except (OSError, subprocess.TimeoutExpired) as exc:
        sys.stderr.write(f"thebees {label} uninstall: failed: {exc}\n")
        return 1
    if proc.returncode != 0:
        detail = (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()
        sys.stderr.write(f"thebees {label} uninstall: failed:\n{detail}\n")
        return 1
    importlib.invalidate_caches()
    print(f"thebees {label}: uninstalled.")
    return 0


def install_addon() -> int:
    return _install_package(package_name=PACKAGE_NAME, subdir="apps/office", label="office")


def uninstall_addon() -> int:
    return _uninstall_package(package_name=PACKAGE_NAME, module_name=MODULE_NAME, label="office")


def run_office_command(args) -> int:
    """Dispatch `thebees office [install|uninstall]`."""
    if (refused := spawn.refuse_if_worker("office")) is not None:
        return refused

    action = getattr(args, "office_action", None)
    if action == "install":
        return install_addon()
    if action == "uninstall":
        return uninstall_addon()

    if not is_installed():
        rc = install_addon()
        if rc != 0:
            return rc

    try:
        from thebees_office import server as office_server
    except ModuleNotFoundError:
        sys.stderr.write(
            "thebees office: addon install completed, but `thebees_office` is not importable in this interpreter.\n"
        )
        return 1
    return office_server.run_office(args)
