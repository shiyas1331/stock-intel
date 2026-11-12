"""Project-scoped Spark environment setup.

Call configure() before building a SparkSession. This keeps the two settings Spark
needs on this machine inside the project, so nothing has to be exported in the shell
and no other toolchain on the machine (Android Studio, Gradle) is affected.
"""
import os
import subprocess
import sys

JAVA_VERSION = "17"


def _java_home(version: str) -> str | None:
    try:
        out = subprocess.check_output(
            ["/usr/libexec/java_home", "-v", version], stderr=subprocess.DEVNULL
        )
    except (OSError, subprocess.CalledProcessError):
        return None
    return out.decode().strip()


def configure(quiet: bool = False) -> None:
    # Spark launches workers with whatever `python3` is on PATH. On macOS that is the
    # system 3.9, which dies with PYTHON_VERSION_MISMATCH against this 3.11 driver.
    os.environ.setdefault("PYSPARK_PYTHON", sys.executable)
    os.environ.setdefault("PYSPARK_DRIVER_PYTHON", sys.executable)

    # Pin the driver to loopback. Left alone, Spark binds it to whatever routable address
    # the host has, which on a laptop is the Wi-Fi lease and changes with the network.
    # These jobs are local[*], so every component is in this one process and nothing needs
    # to reach it from another host; loopback is both correct and stable. Spark warns about
    # the loopback resolution at startup, and that warning is the intended state here.
    #
    # This is not, however, what ends a long live run. That is the laptop sleeping — see
    # the note in PROJECT.md. The address only ever appeared in the error message because
    # it was the endpoint's name; pinning it changed the name and nothing else.
    os.environ.setdefault("SPARK_LOCAL_IP", "127.0.0.1")

    # PySpark 3.5 does not support Java 21, and the machine's default JDK is 21.
    # The failure it produces never mentions Java, so pin it explicitly here.
    current = os.environ.get("JAVA_HOME", "")
    if current and f"-{JAVA_VERSION}." in current:
        return
    home = _java_home(JAVA_VERSION)
    if home is None:
        sys.exit(
            f"Java {JAVA_VERSION} not found, and PySpark 3.5 cannot run on Java 21.\n"
            f"Install it with:  brew install --cask temurin@{JAVA_VERSION}"
        )
    os.environ["JAVA_HOME"] = home
    if not quiet:
        print(f"Using Java {JAVA_VERSION}: {home}")
