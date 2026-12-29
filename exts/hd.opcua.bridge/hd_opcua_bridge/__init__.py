"""Read-only Bridge API. No implicit connection, file access or dependency on a viewport."""
_owner = None


def get_latest_measurements():
    """All selected tags in the last completed conversion, or () while stopped."""
    owner = _owner
    return owner.latest() if owner is not None else ()


def get_reception_state():
    """Check subscription availability without walking the measurement rows."""
    owner = _owner
    return owner.b.reception_state() if owner is not None else "Stopped"


def show_settings():
    if _owner is not None:
        _owner.show()
