PENDING_NAVIGATION_KEY = "pending_sidebar_navigation"
SIDEBAR_NAVIGATION_KEY = "sidebar_navigation"


def queue_navigation(session_state, destination):
    session_state[PENDING_NAVIGATION_KEY] = destination


def consume_pending_navigation(session_state, options):
    options = tuple(options)
    pending = session_state.pop(PENDING_NAVIGATION_KEY, None)
    if pending in options:
        session_state[SIDEBAR_NAVIGATION_KEY] = pending
    elif session_state.get(SIDEBAR_NAVIGATION_KEY) not in options:
        session_state[SIDEBAR_NAVIGATION_KEY] = options[0]
    return session_state[SIDEBAR_NAVIGATION_KEY]
