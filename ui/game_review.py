import io
from html import escape

import chess
import chess.pgn
import chess.svg
import streamlit as st
import streamlit.components.v2 as components_v2

from core.chess_com import (
    fetch_game_pgn,
    get_active_username,
    get_current_rapid_rating
)
from core.game_coach import (
    analyze_game_for_review,
    build_game_lessons,
)
from core.game_import import (
    import_recent_games,
    import_status_message,
    load_more_games,
)
from core.llm_explainer import (
    generate_game_response,
    get_llm_provider,
    is_llm_enabled,
)
from core.review_packet import (
    build_review_packet,
    save_review_packet,
)
from core.review_response import parse_review_response
from database.db import (
    get_game_count,
    get_game_pgn,
    get_game_review,
    get_import_progress,
    get_recent_games,
    save_game_pgn,
    save_game_review,
)


CLASSIFICATION_COLORS = {
    "Brilliant": "#1bada6",
    "Great": "#81b64c",
    "Best": "#81b64c",
    "Excellent": "#a4d05d",
    "Good": "#81b64c",
    "Book": "#75a9b8",
    "Inaccuracy": "#f0c15a",
    "Mistake": "#ffa459",
    "Miss": "#e09a5b",
    "Blunder": "#ca3431",
}

_REVIEW_BOARD_COMPONENT = components_v2.component(
    "chessmentor_review_board",
    html="<div id='chessmentor-board-root'></div>",
    css="""
#chessmentor-board-root { width:100%; height:650px; display:flex;
  align-items:center; justify-content:center; overflow:hidden;
  background:#20231f; }
#chessmentor-board-root svg { width:min(100%,760px); height:auto;
  display:block; }
.cm-piece { will-change:transform; }
.cm-capture { opacity:.48; transition:opacity 140ms ease-out; }
@media (prefers-reduced-motion: reduce) {
  .cm-piece { transition:none !important; }
}
""",
    js="""
export default function(component) {
  const {data, setStateValue, parentElement} = component;
  const root = parentElement.querySelector("#chessmentor-board-root");
  if (!root) return;

  if (!root.__cmBoard) {
    root.__cmBoard = {
      svg: null, pieceLayer: null, squareLayer: null,
      pieces: new Map(), animations: new Map(),
      initializedFen: null, selectedIndex: -1, orientation: null
    };
  }
  const state = root.__cmBoard;

  function squarePosition(square, orientation) {
    const file = square.charCodeAt(0) - 97;
    const rank = Number(square[1]);
    const displayFile = orientation === "black" ? 7 - file : file;
    const displayRank = orientation === "black" ? rank - 1 : 7 - (rank - 1);
    return {x:15 + displayFile * 45, y:15 + displayRank * 45};
  }

  function fenMap(fen) {
    const map = new Map();
    const rows = fen.split(" ")[0].split("/");
    for (let row = 0; row < 8; row++) {
      let file = 0;
      for (const char of rows[row]) {
        if (/\\d/.test(char)) file += Number(char);
        else {
          const rank = 8 - row;
          map.set(String.fromCharCode(97 + file) + rank, char);
          file++;
        }
      }
    }
    return map;
  }

  function pieceId(char) {
    const color = char === char.toUpperCase() ? "white" : "black";
    const names = {k:"king",q:"queen",r:"rook",b:"bishop",n:"knight",p:"pawn"};
    return color + "-" + names[char.toLowerCase()];
  }

  function createPiece(char, square, orientation) {
    const pos = squarePosition(square, orientation);
    const use = document.createElementNS("http://www.w3.org/2000/svg", "use");
    use.setAttribute("href", "#" + pieceId(char));
    use.setAttribute("xlink:href", "#" + pieceId(char));
    use.setAttribute("transform", "translate(" + pos.x + "," + pos.y + ")");
    use.setAttribute("class", "cm-piece");
    use.dataset.square = square;
    use.dataset.piece = char;
    state.pieceLayer.appendChild(use);
    state.pieces.set(square, use);
    return use;
  }

  function cancelAnimations() {
    state.animations.forEach((frame) => cancelAnimationFrame(frame));
    state.animations.clear();
  }

  function applyFinalPosition(fen, orientation) {
    cancelAnimations();
    state.pieceLayer.replaceChildren();
    state.pieces.clear();
    for (const [square, char] of fenMap(fen)) {
      createPiece(char, square, orientation);
    }
  }

  function animateTransform(node, fromSquare, toSquare, orientation, callback) {
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    const from = squarePosition(fromSquare, orientation);
    const to = squarePosition(toSquare, orientation);
    if (reduced) {
      node.setAttribute("transform", "translate(" + to.x + "," + to.y + ")");
      if (callback) callback();
      return;
    }
    const start = performance.now();
    const duration = 210;
    function frame(now) {
      const elapsed = Math.min(1, (now - start) / duration);
      const eased = 1 - Math.pow(1 - elapsed, 3);
      const x = from.x + (to.x - from.x) * eased;
      const y = from.y + (to.y - from.y) * eased;
      node.setAttribute("transform", "translate(" + x + "," + y + ")");
      if (elapsed < 1) {
        state.animations.set(node, requestAnimationFrame(frame));
      } else {
        state.animations.delete(node);
        if (callback) callback();
      }
    }
    cancelAnimationFrame(state.animations.get(node));
    state.animations.set(node, requestAnimationFrame(frame));
  }

  function markLastMove(source, destination) {
    if (!source || !destination) return;
    state.squareLayer.querySelectorAll(".cm-lastmove").forEach((rect) => {
      rect.classList.remove("cm-lastmove");
      rect.removeAttribute("opacity");
    });
    [source, destination].forEach((square) => {
      const rect = state.squareLayer.querySelector('[data-square="' + square + '"]');
      if (rect) {
        rect.classList.add("cm-lastmove");
        rect.setAttribute("opacity", "0.42");
      }
    });
  }

  function orientSquares(orientation) {
    state.squareLayer.querySelectorAll("[data-square]").forEach((rect) => {
      const pos = squarePosition(rect.dataset.square, orientation);
      rect.setAttribute("x", pos.x);
      rect.setAttribute("y", pos.y);
    });
  }

  function initialize(boardSvg) {
    const template = document.createElement("template");
    template.innerHTML = boardSvg;
    const svg = template.content.querySelector("svg");
    if (!svg) return;
    svg.setAttribute("aria-label", "Chess position");
    root.replaceChildren(svg);
    state.svg = svg;
    state.squareLayer = document.createElementNS("http://www.w3.org/2000/svg", "g");
    state.pieceLayer = document.createElementNS("http://www.w3.org/2000/svg", "g");
    state.squareLayer.setAttribute("id", "chessmentor-square-layer");
    state.pieceLayer.setAttribute("id", "chessmentor-piece-layer");
  }

  function ensureBoard(payload) {
    if (!state.svg) {
      initialize(payload.board_svg);
      const svg = state.svg;
      const defs = svg.querySelector("defs");
      if (!defs) return;

      const existingRects = Array.from(svg.querySelectorAll("rect.square"));
      existingRects.forEach((rect) => {
        if (!rect.classList.contains("square")) return;
        const match = Array.from(rect.classList).find((name) => /^[a-h][1-8]$/.test(name));
        if (match) rect.dataset.square = match;
      });

      const desc = svg.querySelector("desc");
      if (desc) desc.remove();
      existingRects.forEach((rect) => {
        if (rect.dataset.square) state.squareLayer.appendChild(rect);
      });
      svg.appendChild(state.squareLayer);
      svg.appendChild(state.pieceLayer);

      const originalUses = Array.from(svg.querySelectorAll("use"));
      originalUses.forEach((use) => use.remove());
      applyFinalPosition(payload.new_fen, payload.orientation);
      state.initializedFen = payload.new_fen;
      state.orientation = payload.orientation;
      orientSquares(payload.orientation);
    }
  }

  function update(payload) {
    ensureBoard(payload);
    if (!state.svg) return;
    if (state.orientation !== payload.orientation) {
      cancelAnimations();
      state.orientation = payload.orientation;
      orientSquares(payload.orientation);
      applyFinalPosition(payload.new_fen, payload.orientation);
    }
    const adjacent = payload.adjacent === true;
    const direction = payload.direction || "none";
    const oldFen = payload.old_fen;
    const newFen = payload.new_fen;
    if (!adjacent || direction === "none") {
      applyFinalPosition(newFen, payload.orientation);
      markLastMove(payload.source, payload.destination);
      state.initializedFen = newFen;
      return;
    }

    cancelAnimations();
    markLastMove(payload.source, payload.destination);
    const orientation = payload.orientation;
    if (direction === "forward") {
      const sourceNode = state.pieces.get(payload.source);
      const destinationNode = state.pieces.get(payload.destination);
      if (payload.capture_square) {
        const captureNode = state.pieces.get(payload.capture_square);
        if (captureNode) {
          captureNode.classList.add("cm-capture");
          setTimeout(() => {
            captureNode.remove();
            state.pieces.delete(payload.capture_square);
          }, 130);
        }
      }
      if (sourceNode) {
        state.pieces.delete(payload.source);
        state.pieces.set(payload.destination, sourceNode);
        sourceNode.dataset.square = payload.destination;
        animateTransform(sourceNode, payload.source, payload.destination, orientation, () => {
          if (payload.promotion) {
            const href = "#" + pieceId(payload.promotion);
            sourceNode.setAttribute("href", href);
            sourceNode.setAttribute("xlink:href", href);
            sourceNode.dataset.piece = payload.promotion;
          }
          applyFinalPosition(newFen, orientation);
          markLastMove(payload.source, payload.destination);
        });
      } else {
        applyFinalPosition(newFen, orientation);
      }
      if (payload.castling_rooks) {
        const rook = state.pieces.get(payload.castling_rooks.source);
        if (rook) {
          state.pieces.delete(payload.castling_rooks.source);
          state.pieces.set(payload.castling_rooks.destination, rook);
          animateTransform(
            rook,
            payload.castling_rooks.source,
            payload.castling_rooks.destination,
            orientation
          );
        }
      }
    } else {
      const reverseSource = payload.destination;
      const reverseDestination = payload.source;
      const moving = state.pieces.get(reverseSource);
      if (payload.capture_square) {
        const restoredChar = fenMap(payload.restore_fen).get(payload.capture_square);
        if (restoredChar) createPiece(restoredChar, payload.capture_square, orientation);
      }
      if (moving) {
        state.pieces.delete(reverseSource);
        state.pieces.set(reverseDestination, moving);
        moving.dataset.square = reverseDestination;
        animateTransform(moving, reverseSource, reverseDestination, orientation, () => {
          if (payload.promotion) {
            const pawnChar = payload.moving_color === "white" ? "P" : "p";
            const href = "#" + pieceId(pawnChar);
            moving.setAttribute("href", href);
            moving.setAttribute("xlink:href", href);
            moving.dataset.piece = pawnChar;
          }
          applyFinalPosition(newFen, orientation);
          markLastMove(payload.source, payload.destination);
        });
      } else {
        applyFinalPosition(newFen, orientation);
      }
      if (payload.castling_rooks) {
        const rook = state.pieces.get(payload.castling_rooks.destination);
        if (rook) {
          state.pieces.delete(payload.castling_rooks.destination);
          state.pieces.set(payload.castling_rooks.source, rook);
          animateTransform(
            rook,
            payload.castling_rooks.destination,
            payload.castling_rooks.source,
            orientation
          );
        }
      }
    }
  }

  root.addEventListener("keydown", (event) => {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    const target = event.target;
    if (target && (target.tagName === "INPUT" || target.tagName === "TEXTAREA" ||
      target.tagName === "SELECT")) return;
    event.preventDefault();
    const next = event.key === "ArrowLeft"
      ? Math.max(0, data.selected_index - 1)
      : Math.min(data.total_moves - 1, data.selected_index + 1);
    setStateValue("ply", next);
  });

  update(data);
}
""",
)


def _format_score(score, player):
    if score["type"] == "mate":
        mate_in = score["value"]
        if mate_in is None:
            return f"Forced mate for {player}; distance unavailable"
        if mate_in > 0:
            return f"Forced mate in {mate_in} for {player}"
        if mate_in < 0:
            return f"Forced mate in {abs(mate_in)} against {player}"
        return f"{player} is checkmated"

    return f"{score['value'] / 100:+.2f}"


def _review_moves(pgn_text, lessons):
    game = chess.pgn.read_game(io.StringIO(pgn_text or ""))
    if game is None:
        raise ValueError("Could not read the selected game's PGN.")

    lessons_by_ply = {
        lesson["ply_index"]: lesson
        for lesson in lessons
        if "ply_index" in lesson
    }
    lessons_by_id = {
        lesson["move_id"]: lesson
        for lesson in lessons
        if lesson.get("move_id")
    }
    board = game.board()
    moves = []
    for ply_index, move in enumerate(game.mainline_moves(), start=1):
        move_id = f"M{ply_index:03d}"
        lesson = lessons_by_id.get(
            move_id,
            lessons_by_ply.get(ply_index),
        )
        moves.append({
            "move_id": move_id,
            "ply_index": ply_index,
            "move_number": board.fullmove_number,
            "color": "White" if board.turn == chess.WHITE else "Black",
            "san": board.san(move),
            "fen": board.fen(),
            "from_square": chess.square_name(move.from_square),
            "to_square": chess.square_name(move.to_square),
            "lesson": lesson,
        })
        board.push(move)
        moves[-1]["fen_after"] = board.fen()
    return moves


def _position_for_ply(pgn_text, ply_index):
    game = chess.pgn.read_game(io.StringIO(pgn_text or ""))
    if game is None:
        raise ValueError("Could not read the selected game's PGN.")
    if ply_index < 0:
        raise ValueError("Ply index cannot be negative.")

    board = game.board()
    for move in list(game.mainline_moves())[:ply_index]:
        if move not in board.legal_moves:
            raise ValueError("PGN contains an illegal move.")
        board.push(move)
    return board


def _clamp_move_index(index, move_count):
    if move_count <= 0:
        return 0
    try:
        index = int(index)
    except (TypeError, ValueError):
        return 0
    return max(0, min(index, move_count - 1))


def _set_review_ply(move_index):
    move_index = _clamp_move_index(move_index, 1_000_000)
    st.session_state["review_move_index"] = move_index


def _handle_review_board_ply_change():
    state = st.session_state.get("review_board")
    if isinstance(state, dict):
        ply = state.get("ply")
        if isinstance(ply, int):
            _set_review_ply(ply)


def _render_board(move=None, flipped=False, total_moves=0, current_index=0):
    board = chess.Board(move.get("fen_after", move["fen"])) if move else chess.Board()
    squares = []
    arrows = []
    lastmove = None

    if move:
        source = chess.parse_square(move["from_square"])
        target = chess.parse_square(move["to_square"])
        lastmove = chess.Move(source, target)
        lesson = move["lesson"]
        recommended_move = (
            lesson.get("recommended_move")
            if lesson
            else None
        )
        if recommended_move:
            try:
                before_board = chess.Board(move["fen"])
                suggested = before_board.parse_san(recommended_move)
                arrows = [
                    chess.svg.Arrow(
                        suggested.from_square,
                        suggested.to_square,
                        color="#81b64c",
                    )
                ]
            except ValueError:
                arrows = []

    board_svg = chess.svg.board(
        board=board,
        size=760,
        flipped=flipped,
        squares=squares,
        lastmove=lastmove,
        coordinates=True,
        arrows=arrows,
        colors={
            "square light": "#d8b98b",
            "square dark": "#805b3b",
            "square light lastmove": "#f2ae54",
            "square dark lastmove": "#d9943f",
            "margin": "#262421",
        },
    )
    return board_svg


def _build_board_transition(
    moves,
    *,
    old_index,
    selected_index,
    flipped,
):
    selected_index = _clamp_move_index(selected_index, len(moves))
    old_index = _clamp_move_index(old_index, len(moves))

    if selected_index == old_index:
        move = moves[selected_index]
        old_fen = move["fen"]
        new_fen = move.get("fen_after", move["fen"])
        direction = "none"
    elif selected_index == old_index + 1:
        move = moves[selected_index]
        old_fen = move["fen"]
        new_fen = move["fen_after"]
        direction = "forward"
    elif selected_index == old_index - 1:
        move = moves[old_index]
        old_fen = move["fen_after"]
        new_fen = move["fen"]
        direction = "reverse"
    else:
        move = moves[selected_index]
        old_fen = move["fen"]
        new_fen = move["fen_after"]
        direction = "none"

    before_board = chess.Board(move["fen"])
    after_board = chess.Board(move.get("fen_after", move["fen"]))
    source = move.get("from_square")
    destination = move.get("to_square")

    try:
        move_object = before_board.parse_san(move.get("san", ""))
    except (ValueError, KeyError):
        move_object = None
        for candidate in before_board.legal_moves:
            if source and destination:
                if (
                    chess.square_name(candidate.from_square) == source
                    and chess.square_name(candidate.to_square) == destination
                ):
                    move_object = candidate
                    break
    if move_object is not None:
        if source is None:
            source = chess.square_name(move_object.from_square)
        if destination is None:
            destination = chess.square_name(move_object.to_square)
        if "fen_after" not in move:
            before_board.push(move_object)
            new_fen = before_board.fen()
            after_board = chess.Board(new_fen)
        for candidate in before_board.legal_moves:
            if (
                chess.square_name(candidate.from_square) == source
                and chess.square_name(candidate.to_square) == destination
            ):
                move_object = candidate
                break

    capture_square = None
    promotion = None
    castling_rooks = None
    moving_piece = before_board.piece_at(chess.parse_square(source))
    moving_color = (
        "white" if moving_piece and moving_piece.color == chess.WHITE
        else "black"
    )

    if move_object is not None:
        if before_board.is_en_passant(move_object):
            target_square = chess.parse_square(destination)
            capture_square = chess.square_name(
                target_square - 8
                if before_board.turn == chess.WHITE
                else target_square + 8
            )
        elif before_board.is_capture(move_object):
            capture_square = destination

        if move_object.promotion:
            promotion = chess.piece_symbol(move_object.promotion)
            promotion = (
                promotion.upper()
                if before_board.turn == chess.WHITE
                else promotion.lower()
            )

        if before_board.is_castling(move_object):
            source_square = chess.parse_square(source)
            destination_square = chess.parse_square(destination)
            rank = chess.square_rank(source_square)
            if chess.square_file(destination_square) == 6:
                rook_source = chess.square_name(chess.square(7, rank))
                rook_destination = chess.square_name(chess.square(5, rank))
            else:
                rook_source = chess.square_name(chess.square(0, rank))
                rook_destination = chess.square_name(chess.square(3, rank))
            castling_rooks = {
                "source": rook_source,
                "destination": rook_destination,
            }

    return {
        "board_svg": _render_board(move, flipped=flipped),
        "old_fen": old_fen,
        "new_fen": new_fen,
        "restore_fen": move["fen"],
        "source": source,
        "destination": destination,
        "capture_square": capture_square,
        "promotion": promotion,
        "castling_rooks": castling_rooks,
        "moving_color": moving_color,
        "orientation": "black" if flipped else "white",
        "selected_index": selected_index,
        "total_moves": len(moves),
        "adjacent": abs(selected_index - old_index) == 1,
        "direction": direction,
    }


def _render_review_board_component(
    board_svg,
    *,
    selected_index,
    total_moves,
    transition=None,
):
    data = transition or {
        "board_svg": board_svg,
        "old_fen": chess.Board().fen(),
        "new_fen": chess.Board().fen(),
        "restore_fen": chess.Board().fen(),
        "source": None,
        "destination": None,
        "capture_square": None,
        "promotion": None,
        "castling_rooks": None,
        "moving_color": None,
        "orientation": "white",
        "selected_index": selected_index,
        "total_moves": total_moves,
        "adjacent": False,
        "direction": "none",
    }
    _REVIEW_BOARD_COMPONENT(
        data=data,
        default={"ply": selected_index},
        key="review_board",
        on_ply_change=_handle_review_board_ply_change,
        height=650,
        width="stretch",
    )


def _classification_label(classification):
    if isinstance(classification, str):
        for label in CLASSIFICATION_COLORS:
            if classification.casefold() == label.casefold():
                return label
    return "Mistake"


def _game_player_color(game, username):
    username_lower = username.strip().casefold()
    white_player = str(game["white_player"] or "").casefold()
    black_player = str(game["black_player"] or "").casefold()
    if white_player == username_lower:
        return "White"
    if black_player == username_lower:
        return "Black"
    return None


def _render_eval_graph(lessons, total_plies, current_index=None):
    points = []
    for lesson in lessons:
        score = lesson.get("score_after", {})
        if score.get("type") == "cp" and score.get("value") is not None:
            points.append((lesson["ply_index"], score["value"] / 100))

    if not points:
        st.caption("Evaluation graph is unavailable for this game.")
        return

    values = [value for _, value in points]
    minimum = min(values)
    maximum = max(values)
    if minimum == maximum:
        minimum -= 0.5
        maximum += 0.5
    span = maximum - minimum
    coordinates = [
        (
            12 + 256 * (ply_index - 1) / max(total_plies - 1, 1),
            82 - 68 * (value - minimum) / span,
        )
        for ply_index, value in points
    ]
    path = " ".join(
        ("M" if index == 0 else "L") + f" {x:.1f} {y:.1f}"
        for index, (x, y) in enumerate(coordinates)
    )
    playhead = ""
    if current_index is not None:
        x = 12 + 256 * current_index / max(total_plies - 1, 1)
        playhead = (
            f'<line x1="{x:.1f}" y1="8" x2="{x:.1f}" y2="86" '
            'stroke="#f1eee8" stroke-opacity=".72" stroke-width="1.5"/>'
        )

    st.markdown(
        '<svg viewBox="0 0 280 96" role="img" aria-label="Engine evaluation '
        'at reviewed positions" style="display:block;width:100%;height:96px">'
        '<line x1="8" y1="48" x2="272" y2="48" stroke="#aaa39a" '
        'stroke-opacity=".25"/>'
        '<path d="' + path + '" fill="none" stroke="#81b64c" '
        'stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"/>'
        + playhead
        + "</svg>",
        unsafe_allow_html=True,
    )


def _panel_styles():
    st.markdown(
        """
        <style>
        :root {
            --review-bg:var(--cm-bg);
            --review-panel:var(--cm-panel);
            --review-panel-2:var(--cm-panel-raised);
            --review-line:var(--cm-border);
            --review-text:var(--cm-text);
            --review-muted:var(--cm-muted);
            --review-green:var(--cm-green);
        }
        [data-testid="stAppViewContainer"] { background:var(--review-bg); }
        [data-testid="stMainBlockContainer"] { max-width:1720px; padding-top:1.1rem; }
        [data-testid="stSidebar"] { border-right:1px solid var(--review-line); }
        .review-header {
            display:flex; align-items:flex-end; justify-content:space-between;
            gap:1rem; margin-bottom:.65rem;
        }
        .review-header h2 { margin:0; font-size:1.42rem; }
        .review-match {
            color:var(--review-text); font-size:.91rem; font-weight:700;
            margin-top:.18rem;
        }
        .review-match span { color:var(--review-muted); font-weight:500; }
        .review-subhead { color:var(--review-muted); font-size:.78rem; }
        .review-workspace {
            display:grid; grid-template-columns:minmax(560px,1.58fr) minmax(330px,.82fr);
            gap:18px; align-items:start;
        }
        .review-board-column,.review-coach-column { min-width:0; }
        .review-board-frame {
            background:#22251f; border:1px solid var(--review-line);
            border-radius:8px; padding:10px;
        }
        .review-board-frame svg { width:100% !important; height:auto !important; }
        .review-nav {
            display:grid; grid-template-columns:44px 44px 44px 44px 1fr;
            gap:6px; align-items:center; margin:.55rem 0;
        }
        .review-nav [data-testid="stButton"] button {
            min-height:38px; padding:.3rem; border-radius:5px;
            background:#2a2d27; border:1px solid var(--review-line);
        }
        .review-nav [data-testid="stButton"] button[kind="primary"] {
            background:var(--review-green); color:#fff;
        }
        .review-counter {
            text-align:right; color:var(--review-muted); font-size:.78rem;
            font-variant-numeric:tabular-nums;
        }
        .review-coach {
            background:var(--review-panel); border:1px solid var(--review-line);
            border-radius:8px; overflow:hidden;
        }
        .review-coach-main { padding:.85rem 1rem .9rem; }
        .review-coach-main h3 { margin:.18rem 0 .55rem; font-size:1.28rem; }
        .review-explanation {
            color:#e7ebe3; line-height:1.58; font-size:.94rem;
        }
        .review-coach-section {
            border-top:1px solid var(--review-line); padding:.72rem 1rem;
        }
        .review-coach-section h4 { margin:0 0 .45rem; font-size:.72rem;
            color:var(--review-muted); letter-spacing:.08em; text-transform:uppercase; }
        .review-data-row {
            display:flex; justify-content:space-between; gap:.8rem;
            align-items:center; min-height:29px;
            border-bottom:1px solid rgba(238,242,234,.055);
        }
        .review-data-row:last-child { border-bottom:0; }
        .review-data-row span:first-child { color:var(--review-muted); font-size:.78rem; }
        .review-data-row b { font-size:.83rem; font-variant-numeric:tabular-nums; }
        .review-class-badge {
            display:inline-flex; align-items:center; height:24px;
            padding:0 .58rem; border-radius:999px; color:#fff;
            font-size:.72rem; font-weight:800;
        }
        .review-move-panel {
            margin-top:.65rem; background:var(--review-panel);
            border:1px solid var(--review-line); border-radius:8px;
        }
        .review-move-head {
            display:flex; justify-content:space-between; align-items:center;
            padding:.58rem .7rem; border-bottom:1px solid var(--review-line);
        }
        .review-move-head h4 { margin:0; font-size:.78rem; text-transform:uppercase;
            letter-spacing:.07em; color:var(--review-muted); }
        .review-move-list {
            max-height:250px; overflow-y:auto; padding:.28rem .42rem .42rem;
        }
        .review-move-row {
            display:grid; grid-template-columns:38px minmax(0,1fr) minmax(0,1fr);
            align-items:center; min-height:31px;
        }
        .review-move-number {
            color:var(--review-muted); font-size:.75rem; text-align:right;
            padding-right:.55rem;
        }
        .review-move-row [data-testid="stButton"] button {
            min-height:28px; height:28px; padding:.1rem .42rem;
            border:0; border-radius:4px; background:transparent;
            color:#e8ebe5; text-align:left; font-size:.86rem;
        }
        .review-move-row [data-testid="stButton"] button:hover {
            background:rgba(255,255,255,.055); transform:none; box-shadow:none;
        }
        .review-move-row [data-testid="stButton"] button[kind="primary"] {
            background:rgba(129,182,76,.22); color:#c9ed9c;
            box-shadow:inset 2px 0 0 var(--review-green);
        }
        .review-move-marker {
            display:inline-block; width:8px; height:8px; border-radius:50%;
            margin-right:.38rem; vertical-align:.02rem;
        }
        .review-key-moment {
            padding:.42rem .7rem; border-top:1px solid var(--review-line);
        }
        .review-summary-grid {
            display:grid; grid-template-columns:minmax(480px,1.35fr) minmax(320px,.65fr);
            gap:18px;
        }
        .review-summary-panel {
            background:var(--review-panel); border:1px solid var(--review-line);
            border-radius:8px; padding:.8rem;
        }
        .review-class-count {
            display:inline-flex; align-items:center; gap:.4rem;
            margin:.18rem .55rem .18rem 0; color:#dfe3db; font-size:.78rem;
        }
        .review-class-dot { width:8px; height:8px; border-radius:50%; display:inline-block; }
        @media (max-width:1100px) {
            .review-workspace,.review-summary-grid { grid-template-columns:1fr; }
            .review-move-list { max-height:210px; }
        }
        .review-eyebrow {
            color: #a7a096; font-size: .72rem; font-weight: 750;
            letter-spacing: .12em; text-transform: uppercase;
        }
        .review-card {
            background: var(--cm-panel); border: 1px solid var(--cm-border);
            border-radius: 5px; padding: 1rem 1.1rem; margin-bottom: .65rem;
        }
        .review-callout {
            background: var(--cm-panel-raised); color: var(--cm-text); border-radius: 5px;
            padding: .9rem 1rem; font-weight: 550; margin: .4rem 0 1rem;
        }
        .review-score {
            color: #a4d05d; font-variant-numeric: tabular-nums;
            font-weight: 750;
        }
        .review-move {
            color: #f1eee8; font-variant-numeric: tabular-nums;
        }
        .review-badge {
            display: inline-block; min-width: 1.2rem; text-align: center;
            border-radius: 50%; color: #211e1b; font-size: .7rem;
            font-weight: 800; padding: .12rem;
        }
        .review-muted { color: #aaa39a; font-size: .85rem; }
        .review-progress-shell {
            min-height: 58vh; display:flex; align-items:center;
            justify-content:center;
        }
        .review-progress-card {
            width:min(420px, 90vw); text-align:center; color:#f1eee8;
        }
        .review-progress-ring {
            width:118px; height:118px; margin:0 auto 1.2rem;
            border-radius:50%; border:9px solid rgba(255,255,255,.09);
            border-top-color:#81b64c; border-right-color:#81b64c;
            box-shadow:0 12px 32px rgba(0,0,0,.22);
            animation:review-spin 1.05s linear infinite;
        }
        @keyframes review-spin { to { transform:rotate(360deg); } }
        .review-progress-stage { font-size:1.35rem; font-weight:760; }
        .review-progress-note { color:#aaa39a; margin-top:.4rem; }
        .review-layout-board { min-width:0; }
        .review-layout-panel {
            background:var(--cm-panel); border:1px solid var(--cm-border);
            border-radius:5px; padding:.9rem;
        }
        .review-move-table {
            max-height:300px; overflow-y:auto; padding-right:.25rem;
        }
        .review-move-table [data-testid="stButton"] button {
            min-height:2.05rem; border-radius:7px; border:0;
            background:transparent; color:#f1eee8;
        }
        .review-move-table [data-testid="stButton"] button:hover {
            background:rgba(255,255,255,.07); transform:none;
        }
        .review-analysis-row {
            display:flex; justify-content:space-between; gap:.8rem;
            padding:.3rem 0; border-bottom:1px solid rgba(255,255,255,.06);
        }
        .review-classification-dot {
            display:inline-block; width:.55rem; height:.55rem;
            border-radius:50%; margin-right:.45rem; vertical-align:.05rem;
        }
        .review-board-controls [data-testid="stButton"] button {
            min-height:2.25rem;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )


def _render_review_progress(stage, slot=None):
    target = slot if slot is not None else st
    target.markdown(
        '<div class="review-progress-shell">'
        '<div class="review-progress-card">'
        '<div class="review-progress-ring"></div>'
        f'<div class="review-progress-stage">{escape(stage)}</div>'
        '<div class="review-progress-note">Preparing your game review</div>'
        '</div></div>',
        unsafe_allow_html=True,
    )


def _format_probability(probability):
    if probability is None:
        return "Unavailable"
    try:
        return f"{float(probability) * 100:.1f}%"
    except (TypeError, ValueError):
        return "Unavailable"


def _format_probability_change(lesson):
    before = lesson.get("best_win_probability")
    after = lesson.get("played_win_probability")
    if before is None or after is None:
        return "Unavailable"
    try:
        return f"{(float(after) - float(before)) * 100:+.1f} pp"
    except (TypeError, ValueError):
        return "Unavailable"


def _game_selector():
    username = get_active_username(st.session_state)
    if not username:
        st.info("Set your Chess.com account in Settings to browse games.")
        return None, ""

    progress = get_import_progress(username)
    if progress is None:
        try:
            with st.spinner("Fetching your recent game summaries..."):
                result = import_recent_games(username)
            st.info(import_status_message(result))
        except Exception as error:
            st.error(f"Could not fetch recent games: {error}")
        progress = get_import_progress(username)

    games = get_recent_games(
        limit=get_game_count(username=username),
        username=username,
        include_pgn=False,
    )
    options = {
        (
            f"{game['white_player']} vs {game['black_player']} · "
            f"{game['result']} · {game['played_at'] or 'Date unavailable'} "
            f"· {game['time_control'] or game['time_class'] or 'Time control unavailable'} "
            f"· {'Rated' if game['rated'] == 1 else 'Unrated' if game['rated'] == 0 else 'Status unavailable'} "
            f"· #{game['id']}"
        ): game
        for game in games
    }

    if st.button(
        "Load More Games",
        key="load_more_chess_com_games",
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

    if not options:
        st.info("No games found for this account.")
        return None, username

    requested_id = st.session_state.get("review_game_id")
    selected_index = next(
        (
            index for index, game in enumerate(options.values())
            if game["id"] == requested_id
        ),
        0,
    )
    selected_game_label = st.selectbox(
        "Select a game",
        list(options),
        index=selected_index,
        key="review_game_select",
    )
    selected_game = dict(options[selected_game_label])
    st.session_state["review_game_id"] = selected_game["id"]
    return selected_game, username


def _show_summary(selected_game, lessons, moves, rating, player_color):
    selected_game = dict(selected_game)
    result = selected_game.get("result") or "*"
    st.markdown(
        '<div class="review-header">'
        '<div><div class="review-subhead">GAME REVIEW</div>'
        f'<h2>{escape(selected_game["white_player"])} '
        f'<span class="review-subhead">vs</span> '
        f'{escape(selected_game["black_player"])}</h2>'
        f'<div class="review-match">{escape(result)}'
        f'<span> · {escape(selected_game.get("played_at") or "Date unavailable")}</span>'
        '</div></div>'
        '</div>',
        unsafe_allow_html=True,
    )

    left, right = st.columns([1.55, 0.75], gap="large")
    with left:
        board_svg = _render_board()
        st.markdown(
            '<div class="review-board-frame">',
            unsafe_allow_html=True,
        )
        st.html(
            '<div style="width:100%;max-width:760px;margin:auto">'
            + board_svg
            + "</div>"
        )
        st.markdown("</div>", unsafe_allow_html=True)

    with right:
        st.markdown('<div class="review-summary-panel">', unsafe_allow_html=True)
        st.markdown("#### Review overview")
        st.caption(f"{len(moves)} half-moves · Playing as {player_color}")
        if rating:
            st.markdown(
                '<div class="review-data-row">'
                '<span>Rapid rating</span>'
                f'<b>{rating}</b></div>',
                unsafe_allow_html=True,
            )
        counts = {label: 0 for label in CLASSIFICATION_COLORS}
        for move in moves:
            lesson = move["lesson"]
            if lesson:
                counts[_classification_label(lesson.get("classification"))] += 1
        counts_html = "".join(
            f'<span class="review-class-count">'
            f'<span class="review-class-dot" style="background:{CLASSIFICATION_COLORS[label]}"></span>'
            f'{escape(label)} <b>{count}</b></span>'
            for label, count in counts.items() if count
        )
        st.markdown(
            '<div style="margin:.7rem 0">'
            + (counts_html or '<span class="review-subhead">No classifications saved.</span>')
            + "</div>",
            unsafe_allow_html=True,
        )
        st.markdown("**Evaluation**")
        _render_eval_graph(lessons, len(moves))
        st.markdown("</div>", unsafe_allow_html=True)
        if st.button("Start Review", type="primary", use_container_width=True,
                     key="start_game_review"):
            st.session_state["review_mode"] = "active"
            st.session_state["review_move_index"] = 0
            st.rerun()


def _show_active_review(selected_game, lessons, moves, player_color):
    selected_game = dict(selected_game)
    if not moves:
        st.info("This game has no moves to review.")
        return
    current_index = _clamp_move_index(st.session_state.get("review_move_index", 0), len(moves))
    st.session_state["review_move_index"] = current_index
    current_move = moves[current_index]
    lesson = current_move["lesson"]
    previous_index = _clamp_move_index(
        st.session_state.get("review_last_move_index", current_index),
        len(moves),
    )
    transition = _build_board_transition(
        moves,
        old_index=previous_index,
        selected_index=current_index,
        flipped=st.session_state.get("review_board_flipped", player_color == "Black"),
    )
    st.session_state["review_last_move_index"] = current_index
    header_left, header_right = st.columns([4, 1])
    with header_left:
        st.markdown(
            '<div class="review-header"><div>'
            '<div class="review-subhead">GAME REVIEW</div>'
            f'<div class="review-match">{escape(selected_game.get("white_player", "White"))} '
            f'<span>vs</span> {escape(selected_game["black_player"])} '
            f'<span>· {escape(selected_game.get("result") or "*")}</span></div>'
            '</div></div>',
            unsafe_allow_html=True,
        )
    with header_right:
        if st.button("Back to Summary", use_container_width=True):
            st.session_state["review_mode"] = "summary"
            st.rerun()

    workspace_left, workspace_right = st.columns([1.58, 0.82], gap="large")
    with workspace_left:
        flipped = st.session_state.get("review_board_flipped", player_color == "Black")
        board_svg = _render_board(
            current_move,
            flipped=flipped,
            total_moves=len(moves),
            current_index=current_index,
        )
        st.markdown('<div class="review-board-frame">', unsafe_allow_html=True)
        _render_review_board_component(
            board_svg,
            selected_index=current_index,
            total_moves=len(moves),
            transition=transition,
        )
        st.markdown("</div>", unsafe_allow_html=True)

        nav1, nav2, nav3, nav4, nav_counter = st.columns([.8, .8, .8, .8, 3])
        nav_actions = (
            ("|‹", 0, "First"),
            ("‹", max(0, current_index - 1), "Previous"),
            ("›", min(len(moves) - 1, current_index + 1), "Next"),
            ("›|", len(moves) - 1, "Last"),
        )
        for column, (label, target, aria) in zip(
            (nav1, nav2, nav3, nav4),
            nav_actions,
        ):
            column.button(
                label,
                key=f"review_control_{selected_game['id']}_{aria}",
                use_container_width=True,
                disabled=target == current_index,
                on_click=_set_review_ply,
                args=(target,),
            )
        nav_counter.markdown(
            f'<div class="review-counter">Move {current_index + 1} / {len(moves)}</div>',
            unsafe_allow_html=True,
        )

        orientation = st.radio(
            "Board side",
            options=["White", "Black"],
            index=1 if flipped else 0,
            horizontal=True,
            label_visibility="collapsed",
            key=f"review_orientation_{selected_game['id']}",
        )
        if orientation and ((orientation == "Black") != flipped):
            st.session_state["review_board_flipped"] = orientation == "Black"
            st.rerun()

        st.markdown('<div class="review-move-panel">', unsafe_allow_html=True)
        st.markdown(
            '<div class="review-move-head"><h4>Move history</h4></div>',
            unsafe_allow_html=True,
        )
        move_filter = st.radio(
            "Move filter",
            ["All", "My moves", "Critical"],
            horizontal=True,
            label_visibility="collapsed",
            key=f"review_move_filter_{selected_game['id']}",
        )
        critical_labels = {
            "Brilliant", "Great", "Miss", "Inaccuracy", "Mistake", "Blunder"
        }
        visible = []
        for move in moves:
            move_lesson = move["lesson"]
            if move_filter == "My moves" and move["color"] != player_color:
                continue
            if move_filter == "Critical":
                if not move_lesson:
                    continue
                if _classification_label(move_lesson.get("classification")) not in critical_labels:
                    continue
            visible.append(move)

        with st.container(height=245, border=False):
            st.markdown('<div class="review-move-list">', unsafe_allow_html=True)
            visible_indexes = {move["ply_index"] - 1 for move in visible}
            for index in range(0, len(moves), 2):
                white_move = moves[index]
                black_move = moves[index + 1] if index + 1 < len(moves) else None
                if (
                    white_move["ply_index"] - 1 not in visible_indexes
                    and (
                        black_move is None
                        or black_move["ply_index"] - 1 not in visible_indexes
                    )
                ):
                    continue
                number_column, white_column, black_column = st.columns([.52, 1, 1])
                number_column.markdown(
                    f'<span class="review-move-number">{white_move["move_number"]}.</span>',
                    unsafe_allow_html=True,
                )
                for column, move in ((white_column, white_move), (black_column, black_move)):
                    if move is None:
                        continue
                    if move["ply_index"] - 1 not in visible_indexes:
                        continue
                    label = None
                    color = "#9da99e"
                    if move["lesson"]:
                        label = _classification_label(move["lesson"].get("classification"))
                        color = CLASSIFICATION_COLORS[label]
                    marker = (
                        f'<span class="review-move-marker" style="background:{color}"></span>'
                        if label else ""
                    )
                    selected = move["ply_index"] - 1 == current_index
                    column.markdown(marker, unsafe_allow_html=True)
                    column.button(
                        move["san"],
                        key=f"review_move_{selected_game['id']}_{move['ply_index']}",
                        type="primary" if selected else "secondary",
                        use_container_width=True,
                        on_click=_set_review_ply,
                        args=(move["ply_index"] - 1,),
                    )
            st.markdown("</div>", unsafe_allow_html=True)
        st.markdown("</div>", unsafe_allow_html=True)

        key_moves = []
        for move in moves:
            move_lesson = move["lesson"]
            if not move_lesson:
                continue
            label = _classification_label(move_lesson.get("classification"))
            if label in {"Brilliant", "Great", "Miss", "Inaccuracy", "Mistake", "Blunder"}:
                key_moves.append(move)
        next_key = next(
            (move for move in key_moves if move["ply_index"] - 1 > current_index),
            None,
        )
        st.markdown('<div class="review-key-moment">', unsafe_allow_html=True)
        km_left, km_right = st.columns([1, 1])
        if next_key:
            km_left.caption("Next key move")
            km_right.button(
                f'{next_key["move_number"]}. {next_key["san"]}',
                use_container_width=True,
                on_click=_set_review_ply,
                args=(next_key["ply_index"] - 1,),
            )
        else:
            km_left.caption("No later key move")
        st.markdown("</div>", unsafe_allow_html=True)

    with workspace_right:
        st.markdown('<div class="review-coach">', unsafe_allow_html=True)
        if lesson:
            label = _classification_label(lesson.get("classification"))
            explanation = lesson.get("explanation")
            st.markdown(
                '<div class="review-coach-main">'
                f'<div class="review-subhead">{escape(current_move["color"].upper())} · '
                f'{current_move["move_number"]}. {escape(current_move["san"])}</div>'
                f'<h3>{escape(current_move["san"])}</h3>'
                f'<span class="review-class-badge" style="background:{CLASSIFICATION_COLORS[label]}">'
                f'{escape(label)}</span>'
                '</div>',
                unsafe_allow_html=True,
            )
            st.markdown(
                '<div class="review-coach-main">'
                '<div class="review-subhead">COACH EXPLANATION</div>'
                f'<div class="review-explanation">{escape(explanation or "No saved coaching lesson is available for this move.")}</div>'
                '</div>',
                unsafe_allow_html=True,
            )
            explanation_source = lesson.get("explanation_source")
            source_labels = {
                "groq": "Groq",
                "ollama": "Ollama",
                "offline": "Offline fallback",
            }
            if explanation_source in source_labels:
                st.caption(f"Explanation: {source_labels[explanation_source]}")
        else:
            st.markdown(
                '<div class="review-coach-main">'
                f'<div class="review-subhead">{escape(current_move["color"].upper())} · '
                f'{current_move["move_number"]}. {escape(current_move["san"])}</div>'
                f'<h3>{escape(current_move["san"])}</h3>'
                '<div class="review-subhead">No coaching lesson is saved for this move.</div>'
                '</div>',
                unsafe_allow_html=True,
            )

        if lesson:
            before_score = lesson.get("score_before")
            after_score = lesson.get("score_after")
            best_move = lesson.get("recommended_move") or lesson.get("engine_best_move")
            st.markdown('<div class="review-coach-section">', unsafe_allow_html=True)
            st.markdown("<h4>Chess evidence</h4>", unsafe_allow_html=True)
            evidence_rows = (
                ("Evaluation before", _format_score(before_score, player_color) if before_score else "Unavailable"),
                ("Evaluation after", _format_score(after_score, player_color) if after_score else "Unavailable"),
                ("Best alternative", f"`{best_move}`" if best_move else "Unavailable"),
                ("Win probability", _format_probability(lesson.get("played_win_probability"))),
                ("Win-probability change", _format_probability_change(lesson)),
            )
            for row_label, row_value in evidence_rows:
                st.markdown(
                    '<div class="review-data-row">'
                    f'<span>{escape(row_label)}</span><b>{row_value}</b></div>',
                    unsafe_allow_html=True,
                )
            st.markdown("</div>", unsafe_allow_html=True)

            candidate_moves = lesson.get("candidate_moves") or []
            if candidate_moves:
                st.markdown('<div class="review-coach-section">', unsafe_allow_html=True)
                st.markdown("<h4>Engine evidence</h4>", unsafe_allow_html=True)
                for candidate in candidate_moves[:3]:
                    candidate_move = candidate.get("move")
                    if candidate_move:
                        st.markdown(
                            '<div class="review-data-row">'
                            f'<span>Candidate</span><b>{escape(str(candidate_move))}</b></div>',
                            unsafe_allow_html=True,
                        )
                st.markdown("</div>", unsafe_allow_html=True)

            tactical = lesson.get("brilliant_evidence")
            if isinstance(tactical, dict):
                real_evidence = [
                    str(key).replace("_", " ")
                    for key, value in tactical.items()
                    if value not in (None, False, "", [])
                ]
                if real_evidence:
                    st.markdown('<div class="review-coach-section">', unsafe_allow_html=True)
                    st.markdown("<h4>Tactical evidence</h4>", unsafe_allow_html=True)
                    st.caption(", ".join(real_evidence))
                    st.markdown("</div>", unsafe_allow_html=True)

            if best_move:
                st.markdown('<div class="review-coach-section">', unsafe_allow_html=True)
                if st.button("Show best move", use_container_width=True,
                             key=f"show_best_{selected_game['id']}_{current_move['ply_index']}"):
                    st.session_state["review_show_arrow"] = True
                    st.rerun()
                principal = lesson.get("principal_variations") or {}
                variation = principal.get(best_move)
                if isinstance(variation, dict):
                    moves_line = variation.get("moves")
                else:
                    moves_line = None
                if isinstance(moves_line, list) and moves_line:
                    st.caption("Continuation: " + " ".join(str(move) for move in moves_line))
                st.markdown("</div>", unsafe_allow_html=True)
        st.markdown("</div>", unsafe_allow_html=True)


def show_game_review():
    _panel_styles()
    st.title("♟ Game Review")
    st.caption("YOUR PERSONAL CHESS COACH")
    selected_game, username = _game_selector()
    if selected_game is None:
        return
    selected_game = dict(selected_game)

    game_username = username.strip()
    player_color = _game_player_color(selected_game, game_username)
    if player_color is None:
        st.error(
            "The saved account username does not match either player in "
            "this game. Update the account username and import the game again."
        )
        return

    stored_review = get_game_review(
        game_username,
        selected_game["chess_com_game_id"],
    )
    if (
        stored_review is not None
        and st.session_state.get("analysed_game") != selected_game["id"]
    ):
        st.session_state["game_lessons"] = stored_review["lessons"]
        st.session_state["analysed_game"] = selected_game["id"]
        st.session_state["analysed_game_username"] = game_username.casefold()
        st.session_state["analysed_game_chess_com_id"] = (
            selected_game["chess_com_game_id"]
        )
        st.session_state["analysis_rating"] = stored_review["rating"]
        st.session_state["analysis_rating_username"] = game_username.casefold()

    analysis_key = (
        f"game_review_analysis:{game_username.casefold()}:"
        f"{selected_game['id']}"
    )
    analysis_in_progress = st.session_state.get(analysis_key, False)
    if stored_review is not None:
        review_column, reanalyze_column = st.columns(2)
        with review_column:
            review_requested = st.button(
                "Review Game",
                use_container_width=True,
                disabled=analysis_in_progress,
                key=f"review_game_action_{selected_game['id']}",
            )
    else:
        review_requested = st.button(
            "Review Game",
            use_container_width=True,
            disabled=analysis_in_progress,
            key=f"review_game_action_{selected_game['id']}",
        )
    reanalyze_requested = False
    if stored_review is not None:
        with reanalyze_column:
            reanalyze_requested = st.button(
                "Re-analyze Game",
                use_container_width=True,
                disabled=analysis_in_progress,
                key=f"reanalyze_game_action_{selected_game['id']}",
            )

    if (
        review_requested or reanalyze_requested
    ) and not analysis_in_progress:
        st.session_state[analysis_key] = True
        progress_slot = st.empty()
        try:
            _render_review_progress("Loading game", progress_slot)
            stored_review = get_game_review(
                game_username,
                selected_game["chess_com_game_id"],
            )
            if stored_review is not None and not reanalyze_requested:
                lessons = stored_review["lessons"]
                current_rating = stored_review["rating"]
            else:
                current_rating = (
                    stored_review["rating"]
                    if stored_review is not None
                    and stored_review["rating"] is not None
                    else get_current_rapid_rating(game_username)
                )
                pgn = get_game_pgn(selected_game["id"], game_username)
                if not pgn:
                    pgn = fetch_game_pgn(
                        selected_game.get("archive_url"),
                        selected_game["chess_com_game_id"],
                    )
                    pgn = save_game_pgn(
                        selected_game["id"],
                        game_username,
                        pgn,
                    )
                _render_review_progress("Analysing positions", progress_slot)
                move_analyses = analyze_game_for_review(
                    pgn,
                    player_color=player_color,
                    depth=18,
                )
                _render_review_progress("Classifying moves", progress_slot)
                packet = build_review_packet(
                    {
                        "game_id": selected_game["chess_com_game_id"],
                        "white_player": selected_game["white_player"],
                        "black_player": selected_game["black_player"],
                        "me": game_username,
                        "my_colour": player_color,
                        "result": selected_game["result"] or "*",
                    },
                    pgn,
                    move_analyses,
                )
                save_review_packet(packet)

                use_game_groq = (
                    is_llm_enabled()
                    and get_llm_provider() == "groq"
                )
                parsed_response = None
                provider_explanations = {}
                if use_game_groq and packet["explanation_requests"]:
                    _render_review_progress(
                        "Generating explanations",
                        progress_slot,
                    )
                    raw_response = generate_game_response(packet)
                    if raw_response is not None:
                        parsed_response = parse_review_response(
                            raw_response,
                            packet,
                        )
                        provider_explanations = {
                            explanation["move_id"]:
                            explanation["explanation"]
                            for explanation in parsed_response.explanations
                        }
                else:
                    _render_review_progress(
                        "Generating explanations",
                        progress_slot,
                    )
                lessons = build_game_lessons(
                    move_analyses,
                    current_rating + 50,
                    depth=18,
                    include_all_moves=True,
                    allow_llm=not use_game_groq,
                    provider_explanations=provider_explanations,
                )
                _render_review_progress("Saving review", progress_slot)
                save_game_review(
                    game_username,
                    selected_game["chess_com_game_id"],
                    lessons,
                    rating=current_rating,
                )
                stored_review = {
                    "lessons": lessons,
                    "rating": current_rating,
                }
            st.session_state["game_lessons"] = lessons
            st.session_state["analysed_game"] = selected_game["id"]
            st.session_state["analysed_game_username"] = (
                game_username.casefold()
            )
            st.session_state["analysed_game_chess_com_id"] = (
                selected_game["chess_com_game_id"]
            )
            st.session_state["analysis_rating"] = current_rating
            st.session_state["analysis_rating_username"] = (
                game_username.casefold()
            )
            st.session_state["review_mode"] = "summary"
        except Exception as error:
            st.error(f"Analysis failed: {error}")
        finally:
            progress_slot.empty()
            st.session_state.pop(analysis_key, None)

    if (
        st.session_state.get("analysed_game") != selected_game["id"]
        or st.session_state.get(
            "analysed_game_username",
            "",
        ).casefold() != game_username.casefold()
    ):
        st.info("Analyse this game to see its review and coaching notes.")
        return

    lessons = st.session_state.get("game_lessons", [])
    rating = (
        st.session_state.get("analysis_rating", 0)
        if st.session_state.get(
            "analysis_rating_username",
            "",
        ).casefold() == game_username.casefold()
        else 0
    )
    try:
        pgn = get_game_pgn(selected_game["id"], game_username)
        if not pgn:
            pgn = fetch_game_pgn(
                selected_game.get("archive_url"),
                selected_game["chess_com_game_id"],
            )
            pgn = save_game_pgn(
                selected_game["id"],
                game_username,
                pgn,
            )
        moves = _review_moves(pgn, lessons)
    except ValueError as error:
        st.error(str(error))
        return

    if st.session_state.get("review_mode") == "active":
        _show_active_review(selected_game, lessons, moves, player_color)
    else:
        _show_summary(selected_game, lessons, moves, rating, player_color)
