import streamlit as st

from core.chess_com import get_active_username, get_current_rapid_rating
from core.game_import import (
    import_status_message,
    load_more_games,
    sync_recent_games,
)
from database.db import (
    get_game_count,
    get_game_sync_state,
    get_import_progress,
    get_latest_review_rating,
    get_recent_games,
    get_reviewed_game_ids,
)


PAGE_SIZE = 10


def _set_games_page(page):
    st.session_state["my_games_page"] = page


def _reset_games_page():
    st.session_state["my_games_page"] = 1


def _open_game(game_id):
    st.session_state["review_game_id"] = game_id
    st.session_state["sidebar_navigation"] = "▣ Game Review"
    st.session_state.pop("review_game_select", None)


def _game_result(game):
    username = get_active_username(st.session_state).casefold()
    if not username:
        username = str(game["username"] or "").casefold()
    white = str(game["white_player"] or "").casefold()
    black = str(game["black_player"] or "").casefold()
    result = game["result"]

    if result == "1/2-1/2":
        return "Draw", "draw"
    if result not in ("1-0", "0-1"):
        return "Pending", "draw"

    won_as_white = result == "1-0"
    won = (username == white and won_as_white) or (
        username == black and not won_as_white
    )
    return ("Win", "win") if won else ("Loss", "loss")


def _game_row(game):
    username = get_active_username(st.session_state) or "You"
    white = str(game["white_player"] or "White")
    black = str(game["black_player"] or "Black")
    is_white = username.casefold() == white.casefold()
    opponent = black if is_white else white
    own_rating = game["white_rating"] if is_white else game["black_rating"]
    opponent_rating = game["black_rating"] if is_white else game["white_rating"]
    result, result_class = _game_result(game)
    date = str(game["played_at"] or "Date unavailable").replace(".", "-")
    time_control = game["time_control"] or game["time_class"] or "—"
    rated = (
        "Rated"
        if game["rated"] == 1
        else "Unrated"
        if game["rated"] == 0
        else "Status unavailable"
    )

    with st.container(border=True):
        identity, outcome, details, review = st.columns(
            [2.4, 0.9, 2.5, 1.15],
            vertical_alignment="center",
        )

        with identity:
            st.markdown(f"**{opponent}**")
            st.caption(
                f"Opponent {opponent_rating or '—'}  ·  "
                f"You {username} {own_rating or '—'}"
            )

        with outcome:
            colors = {"win": "#9bd467", "loss": "#eb7777", "draw": "#b2bbb4"}
            st.markdown(
                f"<span style='color:{colors[result_class]};font-weight:750'>"
                f"{result}</span>",
                unsafe_allow_html=True,
            )

        with details:
            st.caption(
                f"{date}  ·  {time_control}  ·  {rated}"
            )

        with review:
            st.button(
                "Review Game",
                key=f"review_game_{game['id']}",
                use_container_width=True,
                on_click=_open_game,
                args=(game["id"],),
            )


def _profile_panel(games, username):
    rating = (
        st.session_state.get("analysis_rating")
        if st.session_state.get(
            "analysis_rating_username",
            "",
        ).casefold() == username.casefold()
        else None
    )
    reviewed_ids = get_reviewed_game_ids(username)
    games_count = get_game_count(username=username)
    if rating is None:
        rating = get_latest_review_rating(username)

    st.markdown("#### Your profile")
    st.markdown(f"**{username or 'Chess.com player'}**")
    st.caption("ChessMentor member")
    st.divider()

    st.caption("CURRENT RAPID")
    st.markdown(f"### {rating if rating is not None else '—'}")
    st.caption(
        "Synced during your latest game review."
        if rating is not None
        else "Analyze a game to sync your rating."
    )

    if username and st.button(
        "Sync Rapid rating",
        key="sync_rapid_rating",
        use_container_width=True,
    ):
        try:
            with st.spinner("Syncing your Chess.com rating..."):
                st.session_state["analysis_rating"] = (
                    get_current_rapid_rating(username)
                )
                st.session_state["analysis_rating_username"] = (
                    username.casefold()
                )
            st.rerun()
        except Exception as error:
            st.error(f"Could not sync Rapid rating: {error}")

    if rating is not None:
        st.caption(f"Next coaching milestone · {rating + 50}")

    st.divider()
    st.markdown("#### Recently reviewed")
    recently_reviewed = [
        game for game in games if game["id"] in reviewed_ids
    ][:3]
    if recently_reviewed:
        for game in recently_reviewed:
            player = game["black_player"] if (
                str(game["username"] or "").casefold()
                == str(game["white_player"] or "").casefold()
            ) else game["white_player"]
            st.caption(f"♟  {player} · {game['played_at'] or 'Recent game'}")
    else:
        st.caption("Your reviewed games will appear here.")

    st.divider()
    st.markdown("#### Training")
    st.caption(f"{len(reviewed_ids)} games reviewed")
    st.progress(min(len(reviewed_ids) / 5, 1.0))
    st.caption(f"{max(5 - len(reviewed_ids), 0)} reviews to your next goal")
    st.caption(f"{games_count} games in your library")


def _show_history(games):
    if not games:
        st.info("Your imported Chess.com games will appear here.")
        st.button(
            "Import games",
            key="empty_history_import",
            on_click=lambda: st.session_state.update(
                sidebar_navigation="▣ Game Review"
            ),
        )
        return
    for game in games:
        _game_row(game)


def _show_statistics(games, username):
    wins = losses = draws = 0
    for game in games:
        _, outcome = _game_result(game)
        if outcome == "win":
            wins += 1
        elif outcome == "loss":
            losses += 1
        else:
            draws += 1

    st.markdown("### Results at a glance")
    win_rate = round(100 * wins / len(games)) if games else 0
    first, second, third, fourth = st.columns(4)
    first.metric("Games imported", get_game_count(username=username))
    second.metric("Wins", wins)
    third.metric("Losses", losses)
    fourth.metric("Win rate", f"{win_rate}%")
    st.caption("Results are calculated from the 100 most recently imported games.")
    st.markdown("#### Recent results")
    if games:
        st.write(f"**{wins} wins**  ·  **{losses} losses**  ·  **{draws} draws**")
    else:
        st.info("Import Chess.com games to start building your statistics.")


def show_statistics():
    st.markdown("### Statistics")
    st.caption("Your results across the 100 most recently imported games.")
    username = get_active_username(st.session_state)
    _show_statistics(
        get_recent_games(
            limit=100,
            username=username,
            include_pgn=False,
        ),
        username,
    )


def show_my_games():
    st.markdown('<div class="cm-eyebrow">Game library</div>', unsafe_allow_html=True)
    st.title("Recent Games")
    st.caption("Your locally saved Chess.com games. The library stays available if sync is offline.")
    username = get_active_username(st.session_state)
    if not username:
        st.info("Set your Chess.com account in Settings to view your games.")
        return

    progress = get_import_progress(username)
    refresh_column, sync_column = st.columns([1, 2.5], vertical_alignment="center")
    with refresh_column:
        if st.button("↻ Refresh games", key="refresh_recent_games", type="primary"):
            try:
                with st.spinner("Checking your latest Chess.com games..."):
                    result = sync_recent_games(username)
                st.session_state["game_import_notice"] = {
                    "username": username.casefold(),
                    "message": import_status_message(result),
                }
                st.rerun()
            except Exception as error:
                st.error(f"Could not refresh games. Your saved library is unchanged: {error}")
    with sync_column:
        last_sync_at = (
            progress["last_sync_at"]
            if progress and progress["last_sync_at"]
            else (
                get_game_sync_state(username) or {}
            ).get("last_sync_at")
        )
        if last_sync_at:
            st.caption(f"Last synchronized · {last_sync_at} UTC")
        else:
            st.caption("Not synchronized yet · Refresh to import your latest games.")

    if st.button(
        "Load More Games",
        key="load_more_games_library",
        use_container_width=True,
        disabled=not progress or not progress["has_more"],
    ):
        try:
            result = load_more_games(username)
            st.session_state["game_import_notice"] = {
                "username": username.casefold(),
                "message": import_status_message(result),
            }
            st.rerun()
        except Exception as error:
            st.error(f"Could not load older games: {error}")

    notice = st.session_state.get("game_import_notice")
    if notice and notice["username"] == username.casefold():
        st.success(notice["message"])
        st.session_state.pop("game_import_notice", None)

    query = st.text_input(
        "Search your games",
        placeholder="Opponent, result, or date",
        label_visibility="collapsed",
        key="my_games_search",
        on_change=_reset_games_page,
    ).strip()
    total_games = get_game_count(search=query, username=username)
    page_count = max(1, (total_games + PAGE_SIZE - 1) // PAGE_SIZE)
    page = st.session_state.get("my_games_page", 1)
    page = min(max(page, 1), page_count)
    st.session_state["my_games_page"] = page

    games = get_recent_games(
        limit=PAGE_SIZE,
        offset=(page - 1) * PAGE_SIZE,
        search=query,
        username=username,
        include_pgn=False,
    )
    recent_games = get_recent_games(
        limit=100,
        username=username,
        include_pgn=False,
    )
    left, right = st.columns([2.35, 1], gap="large")
    with left:
        st.markdown("#### Game history")
        if total_games:
            start = (page - 1) * PAGE_SIZE + 1
            end = min(start + len(games) - 1, total_games)
            st.caption(f"Showing {start}–{end} of {total_games} games")
        _show_history(games)

        if page_count > 1:
            first_page = max(1, min(page - 2, page_count - 4))
            page_numbers = range(first_page, min(first_page + 5, page_count + 1))
            pagination = st.columns(len(page_numbers) + 2)
            pagination[0].button(
                "← Previous",
                key="games_previous",
                disabled=page == 1,
                on_click=_set_games_page,
                args=(page - 1,),
                use_container_width=True,
            )
            for column, page_number in zip(pagination[1:-1], page_numbers):
                column.button(
                    str(page_number),
                    key=f"games_page_{page_number}",
                    type="primary" if page_number == page else "secondary",
                    on_click=_set_games_page,
                    args=(page_number,),
                    use_container_width=True,
                )
            pagination[-1].button(
                "Next →",
                key="games_next",
                disabled=page == page_count,
                on_click=_set_games_page,
                args=(page + 1,),
                use_container_width=True,
            )
    with right:
        with st.container(border=True):
            _profile_panel(recent_games, username)
