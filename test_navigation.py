from ui.navigation import (
    PENDING_NAVIGATION_KEY,
    SIDEBAR_NAVIGATION_KEY,
    consume_pending_navigation,
    queue_navigation,
)


PAGES = ("⌂ Dashboard", "♟ Recent Games", "⚙ Settings")


def test_navigation_callback_queues_destination_without_touching_radio_state():
    state = {SIDEBAR_NAVIGATION_KEY: "⌂ Dashboard"}

    queue_navigation(state, "⚙ Settings")

    assert state[SIDEBAR_NAVIGATION_KEY] == "⌂ Dashboard"
    assert state[PENDING_NAVIGATION_KEY] == "⚙ Settings"


def test_pending_destination_is_consumed_once_and_sidebar_selection_updates():
    state = {SIDEBAR_NAVIGATION_KEY: "⌂ Dashboard"}
    queue_navigation(state, "♟ Recent Games")

    assert consume_pending_navigation(state, PAGES) == "♟ Recent Games"
    assert state[SIDEBAR_NAVIGATION_KEY] == "♟ Recent Games"
    assert PENDING_NAVIGATION_KEY not in state
    assert consume_pending_navigation(state, PAGES) == "♟ Recent Games"


def test_invalid_destination_is_discarded_and_valid_sidebar_choice_survives():
    state = {
        SIDEBAR_NAVIGATION_KEY: "⚙ Settings",
        PENDING_NAVIGATION_KEY: "not a page",
    }

    assert consume_pending_navigation(state, PAGES) == "⚙ Settings"
    assert PENDING_NAVIGATION_KEY not in state


def test_invalid_sidebar_choice_falls_back_to_first_page():
    state = {SIDEBAR_NAVIGATION_KEY: "not a page"}

    assert consume_pending_navigation(state, PAGES) == PAGES[0]
