"""Shared same-volume, no-replace publication primitive."""
import os


def _publish_new(source, destination):
    """Publish a file without replacing an existing target."""
    if os.name == "nt":
        os.rename(source, destination)
    else:
        os.link(source, destination)
        source.unlink()


