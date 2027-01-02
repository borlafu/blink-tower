"use strict";

// Motion events ranked by risk, plus the people and camera-zone settings.
//
// Everything is rendered with textContent: summaries come from a model that
// reads whatever is in front of the camera, and camera names come from Blink.

import { api, hide, show } from "./api.js";

const REFRESH_MS = 15000;

const CATEGORY_LABELS = {
  no_subject: "Nothing there",
  animal: "Animal",
  vehicle: "Vehicle",
  known_person: "Known person",
  mail_carrier: "Mail carrier",
  delivery: "Delivery",
  service_worker: "Service worker",
  unknown_person: "Unknown person",
  unanalyzed: "Needs a look",
};

const ZONE_LABELS = {
  entry: "Entrance",
  private: "Private (indoors, back garden)",
  street: "Faces the street",
};

const RISK_LABELS = { info: "Info", low: "Low", medium: "Medium", high: "High" };

const byId = (id) => document.getElementById(id);
const section = byId("intel");
const statusEl = byId("intel-status");
const listEl = byId("intel-events");
const emptyEl = byId("intel-empty");
const showReviewed = byId("intel-reviewed");
const peopleEl = byId("people-list");
const personForm = byId("person-form");
const personMsg = byId("person-msg");
const zonesEl = byId("zone-list");
const dialog = byId("event-dialog");
const dialogVideo = byId("event-video");
const dialogMsg = byId("event-msg");
const categorySelect = byId("event-category");
const reviewBtn = byId("event-review");
const retryBtn = byId("event-retry");

let events = [];
let rendered = "";
let openEvent = null;
let zones = {};
let cameraNames = [];

function element(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function formatTime(iso) {
  return new Date(iso).toLocaleString([], {
    weekday: "short",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
  });
}

function riskPill(event) {
  if (!event.risk) return element("span", "risk", "Waiting");
  return element("span", `risk risk-${event.risk}`, RISK_LABELS[event.risk]);
}

function title(event) {
  if (!event.category) return "Not analysed yet";
  if (event.people.length) return event.people.join(", ");
  return CATEGORY_LABELS[event.category];
}

function buildCard(event) {
  const card = element("button", "event");
  card.type = "button";
  if (event.reviewed) card.classList.add("reviewed");

  const view = element("div", "event-view");
  if (event.has_thumb) {
    const img = element("img");
    img.alt = "";
    img.src = `/api/intel/events/${event.id}/thumb`;
    view.appendChild(img);
  }

  const head = element("div", "event-head");
  head.append(riskPill(event), element("strong", "", title(event)));

  card.append(
    view,
    head,
    element("div", "event-meta", `${event.camera} · ${formatTime(event.recorded_at)}`),
    element("div", "event-summary", event.summary || event.reasons.join("; "))
  );
  card.addEventListener("click", () => openDialog(event));
  return card;
}

function renderEvents() {
  const key = JSON.stringify(events);
  if (key === rendered) return; // Keeps keyboard focus when nothing changed.
  rendered = key;
  listEl.replaceChildren(...events.map(buildCard));
  emptyEl.classList.toggle("hidden", events.length > 0);
}

function fillDialog(event) {
  openEvent = event;
  byId("event-title").textContent = title(event);
  byId("event-risk").replaceChildren(riskPill(event));
  byId("event-when").textContent = `${event.camera} · ${formatTime(event.recorded_at)}`;
  byId("event-summary").textContent = event.summary || "";
  byId("event-reasons").replaceChildren(
    ...event.reasons.map((reason) => element("li", "", reason))
  );
  categorySelect.value = "";
  reviewBtn.textContent = event.reviewed ? "Mark as not reviewed" : "Mark as reviewed";
  retryBtn.classList.toggle("hidden", event.status !== "failed");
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
  if (status.pending) {
    parts.push(
      status.sent_today >= status.daily_limit
        ? `${status.pending} waiting: today's limit of ${status.daily_limit} clips is used up`
        : `${status.pending} waiting`
    );
  }
  if (!status.last_checked && !status.error) parts.push("Checking for clips…");
  if (status.error) parts.push(status.error);
  statusEl.textContent = parts.join(" · ");
  statusEl.classList.toggle("problem", Boolean(status.error));
}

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
      const remove = element("button", "secondary chip", "Remove");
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
      return label;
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
  cameraNames = [...new Set([...names, ...Object.keys(zones)])].sort();
  renderZones();
});

showReviewed.addEventListener("change", refreshEvents);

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
  await refreshEvents();
  setInterval(refreshEvents, REFRESH_MS);
}
