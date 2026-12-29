"""Kit Bridge session controls and read-only measurements. No viewport dependency."""
_owner = None


def get_latest_measurements(origin=None):
    """Read one snapshot, optionally filtered to HYCONIS, HYSYS or unassigned ("")."""
    owner = _owner
    rows = owner.latest() if owner is not None else ()
    if origin is None:
        return rows
    # Import core modules only after Kit has initialized bundled dependencies.
    from .core.source_rules import select_origin
    return select_origin(rows, origin)


def get_reception_state():
    """Check subscription availability without walking the measurement rows."""
    owner = _owner
    return owner.reception_state() if owner is not None else "Stopped"


def get_connection_state():
    """OPC UA session state, independent of whether any tags are subscribed."""
    owner = _owner
    return owner.connection_state() if owner is not None else "Disconnected"


def request_disconnect():
    """Request teardown on Kit's main loop. False if already idle or disconnecting."""
    owner = _owner
    return owner.request_disconnect() if owner is not None else False


def show_settings():
    """Open the Bridge window from Kit's main thread without forcing a reconnect."""
    if _owner is not None:
        _owner.show()
