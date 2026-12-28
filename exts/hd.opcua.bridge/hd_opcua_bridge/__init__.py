"""Read-only Bridge API. No implicit connection, file access or dependency on a viewport."""
_owner = None


def get_latest_measurements():
    """All selected tags in the last completed conversion, or () while stopped."""
    owner = _owner
    return owner.latest() if owner is not None else ()


def show_settings():
    if _owner is not None:
        _owner.show()
