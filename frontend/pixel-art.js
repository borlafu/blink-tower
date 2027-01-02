"use strict";

// The pixel cameras that watch the page, and the small icons. Both are drawn by
// pixels.js, a classic script shared with the landing page: Px, camera, loop,
// turn, still, ICONS, WHITE, LENS and FIRE come from there.

// Slow on purpose: this page may stay open all day on a small tablet.
const FRAMES_PER_SECOND = 10;
const FLICKER_SECONDS = 0.25;
const POINTER_MEMORY_MS = 4000;
const REST = [-0.7, 0.45];

const pointer = { x: 0, y: 0, at: -Infinity };
for (const type of ["pointermove", "pointerdown"]) {
  addEventListener(
    type,
    (event) => {
      pointer.x = event.clientX;
      pointer.y = event.clientY;
      pointer.at = performance.now();
    },
    { passive: true }
  );
}

/**
 * Draw a camera that turns to look at things.
 *
 * It follows the pointer until ``watch(element)`` gives it something to stare at.
 * ``setAlarm(true)`` turns its lens into a burning eye. It redraws only while it
 * turns or burns. With reduced motion it is drawn once per change.
 */
export function pixelCamera(canvas, { radius, zoom, reach, colors }) {
  const px = new Px(canvas, Math.round(radius * 3), Math.round(radius * 3.15));
  canvas.style.width = `${px.w * zoom}px`;
  let target = null;
  let alarm = false;
  let look = REST;
  let drawn = null;
  let drawnAt = 0;

  function goal() {
    let point = null;
    if (target && target.isConnected) {
      const box = target.getBoundingClientRect();
      point = [box.left + box.width / 2, box.top + box.height / 2];
    } else if (!still && performance.now() - pointer.at < POINTER_MEMORY_MS) {
      point = [pointer.x, pointer.y];
    }
    if (!point) return REST;
    const box = canvas.getBoundingClientRect();
    return [
      (point[0] - box.left - box.width * 0.47) / reach,
      (point[1] - box.top - box.height * 0.53) / reach,
    ];
  }

  function draw(t) {
    look = turn(look, goal());
    const settled = drawn && Math.hypot(look[0] - drawn[0], look[1] - drawn[1]) < 0.02;
    if (settled && !(alarm && t - drawnAt >= FLICKER_SECONDS)) return;
    drawn = look;
    drawnAt = t;
    px.clear();
    camera(px, Math.round(radius * 1.4), Math.round(radius * 1.68), radius, {
      ...WHITE,
      ...colors,
      slit: alarm,
      lens: alarm ? FIRE : LENS,
      look,
      t,
    });
    px.flush();
  }

  loop(canvas, FRAMES_PER_SECOND, draw);

  function redraw() {
    drawn = null;
    if (still) draw(1);
  }

  return {
    watch(element) {
      if (element === target) return;
      target = element;
      redraw();
    },
    setAlarm(on) {
      if (on === alarm) return;
      alarm = on;
      redraw();
    },
  };
}

/** A 16x16 icon from pixels.js, sized in style.css. */
export function pixelIcon(name) {
  const canvas = document.createElement("canvas");
  canvas.className = "icon";
  canvas.setAttribute("aria-hidden", "true");
  const icon = ICONS[name];
  const px = new Px(canvas, 16, 16);
  px.spr(icon, 0, Math.floor((16 - icon.rows.length) / 2));
  px.flush();
  return canvas;
}
