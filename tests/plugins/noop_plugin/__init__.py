"""The smallest plugin: built for extension API level 1, registers nothing.

tests/plugins/test_plugin_loader.py loads it through a real entry point of
the checkorca.plugins group. A plugin package names it in its own
pyproject.toml the same way:

    [project.entry-points."checkorca.plugins"]
    noop = "noop_plugin"
"""

EXTENSION_API_LEVEL = 1


def register(registry: object) -> None:
    """Add nothing: CE runs exactly as without the plugin."""
