"use strict";

// Tile reordering by drag or arrow keys, scoped to one location grid.
//
// Uses pointer events, so a finger works as well as a mouse. A tile is moved only
// by its handle, which keeps the live-view controls, scrolling and text selection
// working. A tile never leaves its own grid, so a camera cannot end up in another
// location.

// Dragging this close to the top or bottom of the window scrolls the page.
const SCROLL_EDGE_PX = 90;
const SCROLL_STEP_PX = 10;

const PREVIOUS_KEYS = ["ArrowLeft", "ArrowUp"];
const NEXT_KEYS = ["ArrowRight", "ArrowDown"];

/**
 * Find the tile that the dragged one should be inserted before, or null to
 * append at the end.
 *
 * In a single column only the height of the pointer matters. In a grid that
 * wraps, it is the first tile that ends below the pointer and has its middle to
 * the right of it, or that starts on a later row.
 */
function tileAfterPointer(container, clientX, clientY) {
  const columns = getComputedStyle(container).gridTemplateColumns.split(" ").length;
  const candidates = [...container.querySelectorAll(".cell:not(.dragging)")];
  return (
    candidates.find((cell) => {
      const box = cell.getBoundingClientRect();
      if (columns === 1) return clientY < box.top + box.height / 2;
      const onLaterRow = clientY < box.top;
      const sameRowAndLeft =
        clientY < box.bottom && clientX < box.left + box.width / 2;
      return onLaterRow || sameRowAndLeft;
    }) || null
  );
}

/** Current camera order of a grid, read straight from the DOM. */
function tileOrder(container) {
  return [...container.querySelectorAll(".cell")].map((cell) => cell.dataset.camera);
}

/**
 * Make ``cell`` movable by its ``handle``.
 *
 * The new order is previewed during the drag. ``onMoved`` is called once at the
 * end, with the grid's resulting camera order, so the caller can persist it.
 */
export function makeDraggable(cell, handle, onMoved) {
  handle.addEventListener("pointerdown", (down) => {
    if (down.button !== 0 || cell.classList.contains("dragging")) return;
    const container = cell.parentElement;
    const before = tileOrder(container).join("\n");
    const point = { x: down.clientX, y: down.clientY };
    const drag = new AbortController();
    let frame = 0;

    const place = () => {
      const next = tileAfterPointer(container, point.x, point.y);
      if (next !== cell.nextElementSibling) container.insertBefore(cell, next);
    };
    const scrollAtEdge = () => {
      const up = point.y < SCROLL_EDGE_PX;
      if (up || point.y > innerHeight - SCROLL_EDGE_PX) {
        scrollBy(0, up ? -SCROLL_STEP_PX : SCROLL_STEP_PX);
        place();
      }
      frame = requestAnimationFrame(scrollAtEdge);
    };
    const end = () => {
      drag.abort();
      cancelAnimationFrame(frame);
      cell.classList.remove("dragging");
      // The tile is gone if the camera list was reloaded during the drag.
      if (!cell.isConnected) return;
      if (tileOrder(container).join("\n") !== before) onMoved(tileOrder(container));
    };
    // On the window, because moving the tile in the page drops pointer capture.
    const listen = (type, listener) =>
      window.addEventListener(
        type,
        (event) => {
          if (event.pointerId === down.pointerId) listener(event);
        },
        { signal: drag.signal }
      );
    listen("pointermove", (move) => {
      if (!frame) {
        cell.classList.add("dragging");
        frame = requestAnimationFrame(scrollAtEdge);
      }
      point.x = move.clientX;
      point.y = move.clientY;
      place();
    });
    listen("pointerup", end);
    listen("pointercancel", end);
  });

  handle.addEventListener("keydown", (event) => {
    const container = cell.parentElement;
    if (PREVIOUS_KEYS.includes(event.key) && cell.previousElementSibling) {
      container.insertBefore(cell, cell.previousElementSibling);
    } else if (NEXT_KEYS.includes(event.key) && cell.nextElementSibling) {
      container.insertBefore(cell.nextElementSibling, cell);
    } else {
      return;
    }
    event.preventDefault();
    handle.focus();
    onMoved(tileOrder(container));
  });
}
