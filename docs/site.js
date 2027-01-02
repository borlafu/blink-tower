"use strict";

// Landing page behaviour: cameras that follow the pointer, and clips you can tap.
// Everything is drawn by pixels.js. With reduced motion, each picture is drawn once.
{
  const byId = (id) => document.getElementById(id);
  const phone = matchMedia("(max-width: 860px)").matches;
  const LENS = ["#2a0508", "#6b0d10", "#c81e1a", "#ff4a2e", "#ff9a62", "#fff0dc"];

  /* ---------- Cameras on the hero wall ---------- */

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

  /** Turn `look` a step towards `goal`, without twisting the head too far. */
  function turn(look, goal) {
    const length = Math.hypot(...goal);
    const scale = length > 1.25 ? 1.25 / length : 1;
    return look.map((v, i) => v + (goal[i] * scale - v) * (still ? 1 : 0.22));
  }

  function wallCamera(canvas, radius, zoom, index) {
    const px = new Px(canvas, Math.round(radius * 3), Math.round(radius * 3.15));
    canvas.style.width = `${px.w * zoom}px`;
    let look = [0, 0];
    let drawn = [9, 9];
    loop(canvas, 15, (t) => {
      let goal = [Math.sin(t * 0.55 + index * 1.3) * 1.05, 0.35 + Math.sin(t * 0.37 + index) * 0.4];
      if (still) goal = [-0.7, 0.45];
      else if (performance.now() - pointer.at < 4000) {
        const box = canvas.getBoundingClientRect();
        goal = [
          (pointer.x - box.left - box.width * 0.45) / 320,
          (pointer.y - box.top - box.height * 0.52) / 320,
        ];
      }
      look = turn(look, goal);
      if (Math.hypot(look[0] - drawn[0], look[1] - drawn[1]) < 0.02) return;
      drawn = look;
      px.clear();
      camera(px, Math.round(radius * 1.4), Math.round(radius * 1.68), radius, {
        ...WHITE,
        lens: LENS,
        shadow: "#cdc9c2",
        look,
        t,
      });
      px.flush();
    });
  }

  const wall = phone
    ? [["cam-main", 34, 3], ["cam-a", 15, 3], ["cam-b", 19, 3]]
    : [["cam-main", 48, 4], ["cam-a", 22, 3], ["cam-b", 26, 3], ["cam-c", 18, 3]];
  wall.forEach(([id, radius, zoom], i) => wallCamera(byId(id), radius, zoom, i));

  /* ---------- Clips to tap ---------- */

  // Made-up events that follow the rules in docs/intelligence.md.
  const CLIPS = [
    ["garden", "Back garden", "High", "Unknown person", "Someone unknown is in a zone you marked private."],
    ["door", "Front door", "Medium", "Unknown person", "Someone unknown is at an entrance by day. The optional second look can recognise couriers."],
    ["hall", "Hallway", "Low", "Ana", "The face matches someone you enrolled."],
    ["porch", "Porch", "Low", "Animal", "Only an animal is visible."],
    ["drive", "Driveway", "Low", "Vehicle", "Only a vehicle is visible."],
    ["patio", "Patio", "Info", "Nothing there", "No person, animal or moving vehicle was found."],
  ];
  const clipList = byId("clips");
  const verdict = byId("verdict");
  const element = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text) node.textContent = text;
    return node;
  };

  const buttons = CLIPS.map(([, name, risk], i) => {
    const button = element("button");
    button.type = "button";
    const label = element("span", "label", name);
    label.append(element("b", risk.toLowerCase(), risk));
    button.append(element("canvas"), label);
    button.addEventListener("click", () => {
      clearInterval(timer);
      verdict.setAttribute("aria-live", "polite");
      pick(i);
    });
    const item = element("li");
    item.append(button);
    clipList.append(item);
    return button;
  });
  const screens = buttons.map((button) => new Px(button.querySelector("canvas"), 72, 42));
  loop(clipList, 6, (t) => screens.forEach((px, i) => scene(px, CLIPS[i][0], t)));

  // The demo camera turns to the chosen clip. A high risk turns its lens to fire.
  let chosen = 0;
  let look = [0.8, 0];
  const radius = phone ? 21 : 34;
  const demo = byId("cam-demo");
  const demoPx = new Px(demo, Math.round(radius * 2.9), Math.round(radius * 3));
  demo.style.width = `${demoPx.w * (phone ? 2 : 4)}px`;
  function drawDemo(t) {
    const from = demo.getBoundingClientRect();
    const to = buttons[chosen].getBoundingClientRect();
    look = turn(look, [
      (to.left + to.width / 2 - from.left - from.width / 2) / (phone ? 180 : 420),
      (to.top + to.height / 2 - from.top - from.height / 2) / (phone ? 260 : 380),
    ]);
    demoPx.clear();
    const high = CLIPS[chosen][2] === "High";
    camera(demoPx, Math.round(radius * 1.4), Math.round(radius * 1.68), radius, {
      ...WHITE,
      line: "#08070a",
      slit: high,
      lens: high ? FIRE : LENS,
      look,
      t,
    });
    demoPx.flush();
  }

  function pick(i) {
    chosen = i;
    const [, , risk, title, reason] = CLIPS[i];
    buttons.forEach((button, j) => button.setAttribute("aria-pressed", String(j === i)));
    const heading = element("h3", "", title);
    heading.prepend(element("b", risk.toLowerCase(), risk));
    verdict.replaceChildren(heading, element("p", "", reason));
    if (still) drawDemo(1);
  }
  pick(0);
  loop(demo, 14, drawDemo);
  const timer = still ? 0 : setInterval(() => pick((chosen + 1) % CLIPS.length), 4500);

  /* ---------- Small pictures and the copy button ---------- */

  sprites();
  document.querySelectorAll("[data-icon]").forEach((canvas) => {
    const icon = ICONS[canvas.dataset.icon];
    const px = new Px(canvas, 16, 16);
    px.spr(icon, 0, Math.floor((16 - icon.rows.length) / 2));
    px.flush();
  });

  const copy = byId("copy");
  copy.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(byId("commands").textContent);
      copy.textContent = "Copied";
    } catch (_) {
      copy.textContent = "Select the text to copy";
    }
  });
}
