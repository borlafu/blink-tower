"use strict";

// Motion events ranked by risk, plus the people and camera-zone settings.
//
// Everything is rendered with textContent: summaries come from a model that
// reads whatever is in front of the camera, and camera names come from Blink.

import { api, hide, show } from "./api.js";
import { pixelCamera } from "./pixel-art.js";

const REFRESH_MS = 15000;

const phone = matchMedia("(max-width: 860px)").matches;
// Clips shown before "Show more", so that the camera wall stays within reach.
const FIRST_CLIPS = phone ? 4 : 8;

const CATEGORY_LABELS = {
  no_subject: "Nothing there",
  animal: "Animal",
  vehicle: "Vehicle",
  known_person: "Known person",
  mail_carrier: "Mail carrier",
  delivery: "Delivery",
  service_worker: "Service worker",
  unknown_person: "Unknown person",
  possible_fall: "Possible fall",
  unanalyzed: "Needs a look",
};

const ZONE_LABELS = {
  entry: "Entrance",
  private: "Private (indoors, back garden)",
  street: "Faces the street",
};

const CARE_LABELS = {
  "": "No care alerts",
  room: "Care: room",
  way_out: "Care: way out",
};

const RISK_LABELS = { info: "Info", low: "Low", medium: "Medium", high: "High" };

const byId = (id) => document.getElementById(id);
const section = byId("intel");
const statusEl = byId("intel-status");
const listEl = byId("intel-events");
const tallyEl = byId("intel-tally");
const moreBtn = byId("intel-more");
const showReviewed = byId("intel-reviewed");
const peopleEl = byId("people-list");
const personForm = byId("person-form");
const personMsg = byId("person-msg");
const zonesEl = byId("zone-list");
const careEl = byId("care");
const careTest = byId("care-test");
const careMsg = byId("care-msg");
const dialog = byId("event-dialog");
const dialogVideo = byId("event-video");
const dialogMsg = byId("event-msg");
const categorySelect = byId("event-category");
const reviewBtn = byId("event-review");
const retryBtn = byId("event-retry");

let events = [];
let rendered = "";
let openEvent = null;
let showAll = false;
let watcher = null;
let zones = {};
let cameraNames = [];
let care = { cameras: {} };

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function formatTime(iso) {
  return new Date(iso).toLocaleString([], {
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function riskPill(event) {
  if (!event.risk) return element("b", "risk", "Waiting");
  return element("b", `risk risk-${event.risk}`, RISK_LABELS[event.risk]);
}

function title(event) {
  if (!event.category) return "Not analysed yet";
  if (event.category !== "possible_fall" && event.people.length) return event.people.join(", ");
  return CATEGORY_LABELS[event.category];
}

/** The reasons behind the risk level, as one sentence. */
function reasonText(event) {
  const text = event.reasons.join(", ");
  if (!text) return "";
  return text[0].toUpperCase() + text.slice(1) + (/[.!?]$/.test(text) ? "" : ".");
}

function buildCard(event) {
  const card = element("button", "event");
  card.type = "button";
  if (event.reviewed) card.classList.add("reviewed");

  const view = element("span", "event-view");
  if (event.has_thumb) {
    const img = element("img");
    img.alt = "";
    img.src = `/api/intel/events/${event.id}/thumb`;
    view.appendChild(img);
  }

  const head = element("span", "event-title", title(event));
  head.append(riskPill(event));

  card.append(
    view,
    head,
    element("span", "event-meta", `${event.camera} · ${formatTime(event.recorded_at)}`),
    element("span", "event-reason", reasonText(event))
  );
  card.addEventListener("click", () => openDialog(event));
  for (const type of ["pointerenter", "focus"]) {
    card.addEventListener(type, () => watcher.watch(card));
  }
  for (const type of ["pointerleave", "blur"]) {
    card.addEventListener(type, watchRiskiest);
  }
  return card;
}

/** The camera stares at the first clip, which is the riskiest. */
function watchRiskiest() {
  watcher.watch(listEl.firstElementChild);
}

/** "1 high, 2 medium" for the clips still to review. */
function tally(waiting) {
  if (!waiting.length) return "Nothing to review.";
  return ["high", "medium", "low", "info", null]
    .map((risk) => [waiting.filter((event) => event.risk === risk).length, risk || "waiting"])
    .filter(([count]) => count)
    .map(([count, name]) => `${count} ${name}`)
    .join(", ");
}

function renderEvents() {
  const key = JSON.stringify([events, showAll]);
  if (key === rendered) return; // Keeps keyboard focus when nothing changed.
  rendered = key;
  const shown = showAll ? events : events.slice(0, FIRST_CLIPS);
  listEl.replaceChildren(...shown.map(buildCard));
  moreBtn.classList.toggle("hidden", events.length <= FIRST_CLIPS);
  moreBtn.textContent = showAll ? "Show fewer" : `Show ${events.length - shown.length} more`;

  const waiting = events.filter((event) => !event.reviewed);
  tallyEl.textContent = tally(waiting);
  watcher.setAlarm(waiting.some((event) => event.risk === "high"));
  watchRiskiest();
}

function fillDialog(event) {
  openEvent = event;
  byId("event-title").textContent = title(event);
  byId("event-risk").replaceChildren(riskPill(event));
  byId("event-reasons").textContent = reasonText(event);
  byId("event-when").textContent = [
    event.camera,
    formatTime(event.recorded_at),
    event.summary,
  ]
    .filter(Boolean)
    .join(" · ");
  categorySelect.value = "";
  reviewBtn.textContent = event.reviewed ? "Mark as not reviewed" : "Mark as reviewed";
  retryBtn.classList.toggle("hidden", event.status === "pending");
}

function openDialog(event) {
  fillDialog(event);
  dialogMsg.textContent = event.has_clip ? "" : "The clip has not been fetched yet.";
  dialogVideo.classList.toggle("hidden", !event.has_clip);
  if (event.has_clip) dialogVideo.src = `/api/intel/events/${event.id}/clip`;
  dialog.showModal();
}

dialog.addEventListener("close", () => {
  dialogVideo.pause();
  dialogVideo.removeAttribute("src");
  dialogVideo.load();
  openEvent = null;
});
byId("event-close").addEventListener("click", () => dialog.close());

function sendJson(method, body) {
  return {
    method,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
}

async function patchEvent(change) {
  dialogMsg.textContent = "";
  try {
    return await api(`/api/intel/events/${openEvent.id}`, sendJson("PATCH", change));
  } catch (err) {
    dialogMsg.textContent = err.message;
    return null;
  }
}

categorySelect.addEventListener("change", async () => {
  if (!categorySelect.value) return;
  const updated = await patchEvent({ category: categorySelect.value });
  if (!updated) return;
  if (openEvent && openEvent.id === updated.id) fillDialog(updated);
  await refreshEvents();
});

reviewBtn.addEventListener("click", async () => {
  if (!(await patchEvent({ reviewed: !openEvent.reviewed }))) return;
  dialog.close();
  await refreshEvents();
});

retryBtn.addEventListener("click", async () => {
  try {
    await api(`/api/intel/events/${openEvent.id}/retry`, { method: "POST" });
    dialog.close();
    await refreshEvents();
  } catch (err) {
    dialogMsg.textContent = err.message;
  }
});

function renderStatus(status) {
  const parts = [];
  if (status.pending) parts.push(`Analysing ${status.pending}…`);
  if (!status.last_checked && !status.error) parts.push("Checking for clips…");
  if (status.error) parts.push(status.error);
  statusEl.textContent = parts.join(" · ");
  statusEl.classList.toggle("problem", Boolean(status.error));
}

/** Who was last seen, recent alerts and what could stop them arriving. */
function renderCare(state) {
  care = state;
  careEl.classList.toggle("hidden", !Object.keys(care.cameras).length);
  byId("care-seen").textContent = care.last_seen
    ? `Someone was last seen ${formatTime(care.last_seen)}.`
    : "Nobody has been seen yet.";

  const phoneEl = byId("care-phone");
  phoneEl.textContent = care.phone
    ? care.problem || "Alerts also go to your phone."
    : "Alerts only show here. Set INTEL_NOTIFY_URL to get them on your phone.";
  phoneEl.classList.toggle("problem", !care.phone || Boolean(care.problem));
  careTest.classList.toggle("hidden", !care.phone);

  byId("care-alerts").replaceChildren(
    ...care.alerts.map((alert) => {
      const row = element("li");
      const late = alert.waiting ? " Not sent to your phone yet." : "";
      row.append(element("strong", "", `${alert.title}.`), ` ${alert.message}${late}`);
      return row;
    })
  );
}

careTest.addEventListener("click", async () => {
  careMsg.textContent = "Sending…";
  try {
    await api("/api/intel/care/test", { method: "POST" });
    careMsg.textContent = "Sent. Check that it reached your phone.";
  } catch (err) {
    careMsg.textContent = err.message;
  }
});

async function refreshEvents() {
  try {
    const query = showReviewed.checked ? "?include_reviewed=true" : "";
    const [status, found] = await Promise.all([
      api("/api/intel/status"),
      api(`/api/intel/events${query}`),
    ]);
    zones = status.zones;
    events = found;
    renderStatus(status);
    renderCare(status.care);
    renderEvents();
  } catch (err) {
    statusEl.textContent = err.message;
    statusEl.classList.add("problem");
  }
}

function renderPeople(people) {
  peopleEl.replaceChildren(
    ...people.map((person) => {
      const row = element("li");
      const photos = person.photos === 1 ? "1 photo" : `${person.photos} photos`;
      const remove = element("button", "secondary", "Remove");
      remove.type = "button";
      remove.setAttribute("aria-label", `Remove ${person.name}`);
      remove.addEventListener("click", async () => {
        try {
          renderPeople(await api(`/api/intel/people/${person.id}`, { method: "DELETE" }));
          personMsg.textContent = `${person.name}'s face data was deleted.`;
        } catch (err) {
          personMsg.textContent = err.message;
        }
      });
      row.append(element("span", "", `${person.name} · ${photos}`), remove);
      return row;
    })
  );
}

personForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  const name = byId("person-name").value.trim();
  const files = [...byId("person-photos").files];
  const button = personForm.querySelector("button");
  button.disabled = true;
  const problems = [];
  let added = 0;
  for (const file of files) {
    personMsg.textContent = `Reading ${file.name}…`;
    try {
      renderPeople(
        await api(`/api/intel/people/photo?name=${encodeURIComponent(name)}`, {
          method: "POST",
          body: file,
        })
      );
      added += 1;
    } catch (err) {
      problems.push(`${file.name}: ${err.message}`);
    }
  }
  personMsg.textContent = [`${added} of ${files.length} photo(s) added.`, ...problems].join(" ");
  button.disabled = false;
  if (!problems.length) personForm.reset();
});

function renderZones() {
  zonesEl.replaceChildren(
    ...cameraNames.map((camera) => {
      const label = element("label", "zone", camera);
      const select = element("select");
      Object.entries(ZONE_LABELS).forEach(([value, text]) => {
        const option = element("option", "", text);
        option.value = value;
        select.appendChild(option);
      });
      select.value = zones[camera] || "entry";
      select.addEventListener("change", async () => {
        try {
          zones = await api("/api/intel/zones", sendJson("PUT", { camera, zone: select.value }));
        } catch (err) {
          select.value = zones[camera] || "entry";
          statusEl.textContent = err.message;
        }
      });
      label.appendChild(select);

      const watch = element("select");
      watch.setAttribute("aria-label", `Care alerts for ${camera}`);
      Object.entries(CARE_LABELS).forEach(([value, text]) => {
        const option = element("option", "", text);
        option.value = value;
        watch.appendChild(option);
      });
      watch.value = care.cameras[camera] || "";
      watch.addEventListener("change", async () => {
        try {
          const body = { camera, watch: watch.value || null };
          renderCare(await api("/api/intel/care", sendJson("PUT", body)));
        } catch (err) {
          watch.value = care.cameras[camera] || "";
          statusEl.textContent = err.message;
        }
      });
      const row = element("div", "camera-row");
      row.append(label, watch);
      return row;
    })
  );
}

// Cameras known to Blink plus any that only appear in a local clips folder.
byId("intel-settings").addEventListener("toggle", async (event) => {
  if (!event.target.open) return;
  try {
    renderPeople(await api("/api/intel/people"));
  } catch (err) {
    personMsg.textContent = err.message;
  }
  let names = events.map((item) => item.camera);
  try {
    names = names.concat((await api("/api/cameras")).map((camera) => camera.name));
  } catch (_) {
    // Not logged in to Blink: the cameras seen in events are still listed.
  }
  cameraNames = [
    ...new Set([...names, ...Object.keys(zones), ...Object.keys(care.cameras)]),
  ].sort();
  renderZones();
});

showReviewed.addEventListener("change", refreshEvents);
moreBtn.addEventListener("click", () => {
  showAll = !showAll;
  renderEvents();
});

/** Show the events panel when clip analysis is switched on. */
export async function startIntel() {
  let status = null;
  try {
    status = await api("/api/intel/status");
  } catch (_) {
    return; // The camera wall reports connection problems itself.
  }
  if (!status.enabled) {
    hide(section);
    return;
  }
  Object.entries(CATEGORY_LABELS)
    .filter(([value]) => value !== "unanalyzed")
    .forEach(([value, text]) => {
      const option = element("option", "", text);
      option.value = value;
      categorySelect.appendChild(option);
    });
  show(section);
  watcher = pixelCamera(byId("intel-camera"), {
    radius: phone ? 20 : 27,
    zoom: phone ? 2 : 3,
    reach: phone ? 220 : 420,
    colors: { line: "#08070a" },
  });
  await refreshEvents();
  setInterval(refreshEvents, REFRESH_MS);
}
