import { readFile } from "node:fs/promises";
import { randomUUID } from "node:crypto";

const appUrl = new URL(process.env.ONE_RADAR_APP_URL || "http://localhost:3013");
const apiBase = new URL("/api", appUrl).toString().replace(/\/$/, "");
const html = await readFile(new URL("../public/one-radar.html", import.meta.url), "utf8");
const start = html.indexOf("function postgresAdapter(){");
const end = html.indexOf("\nlet dbUnsubs=", start);
if (start < 0 || end < 0) throw new Error("Could not find the frontend PostgreSQL adapter");
const makeAdapter = new Function("location", "fetch", `return (${html.slice(start, end)});`);
let sessionCookie = "";
async function authenticatedFetch(input, init = {}) {
  const headers = new Headers(init.headers || {});
  if (sessionCookie) headers.set("cookie", sessionCookie);
  const url = typeof input === "string" && input.startsWith("/") ? new URL(input, appUrl) : input;
  return fetch(url, { ...init, headers });
}
const db = makeAdapter(appUrl, authenticatedFetch)();

async function assertOk(response, label) {
  if (!response.ok) throw new Error(`${label}: HTTP ${response.status} ${await response.text()}`);
  return response;
}

function nextSnapshot(subscribe, predicate = () => true, label = "snapshot") {
  return new Promise((resolve, reject) => {
    let unsubscribe = () => {};
    const timer = setTimeout(() => {
      unsubscribe();
      reject(new Error(`Timed out waiting for ${label}`));
    }, 8000);
    unsubscribe = subscribe(
      (value) => {
        try {
          if (!predicate(value)) return;
          clearTimeout(timer);
          unsubscribe();
          resolve(value);
        } catch (error) {
          clearTimeout(timer);
          unsubscribe();
          reject(error);
        }
      },
      (error) => {
        clearTimeout(timer);
        unsubscribe();
        reject(error);
      },
    );
  });
}

const health = await assertOk(await fetch(new URL("/health", appUrl)), "API health");
if (!(await health.json()).ok) throw new Error("API health response was not ok");
const email = process.env.ONE_RADAR_TEST_EMAIL;
const password = process.env.ONE_RADAR_TEST_PASSWORD;
if (!email || !password) throw new Error("Set ONE_RADAR_TEST_EMAIL and ONE_RADAR_TEST_PASSWORD for the authenticated live integration check");
const login = await assertOk(await fetch(`${apiBase}/auth/login`, {
  method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ email, password }),
}), "Sign in for live integration check");
sessionCookie = login.headers.get("set-cookie")?.split(";", 1)[0] || "";
if (!sessionCookie) throw new Error("The API did not issue a session cookie");
const collectionNames = await (
  await assertOk(await authenticatedFetch(`${apiBase}/collections`), "List collections")
).json();
if (!Array.isArray(collectionNames)) throw new Error("Collection list response is not an array");

// Exercise the adapter against the real API and DB using a throwaway collection.
const collection = `it_${randomUUID().replaceAll("-", "")}`;
const recordId = "adapter-roundtrip";
try {
  const existingCollectionSnapshot = await nextSnapshot(
    (callback, onError) => db.collection("buyers").onSnapshot(callback, onError),
    (snapshot) => Array.isArray(snapshot.docs),
    "buyers collection snapshot",
  );
  console.log(
    `PASS adapter GET collection (buyers): ${existingCollectionSnapshot.docs.length} records`,
  );

  await db.doc(`${collection}/${recordId}`).set({ id: recordId, name: "integration round-trip" });
  const inserted = await nextSnapshot(
    (callback, onError) => db.collection(collection).onSnapshot(callback, onError),
    (snapshot) => snapshot.docs.some((doc) => doc.id === recordId),
    "inserted record in collection snapshot",
  );
  if (inserted.docs.find((doc) => doc.id === recordId)?.data().name !== "integration round-trip") {
    throw new Error("Collection snapshot returned incorrect record data");
  }
  console.log("PASS adapter PUT record → PostgreSQL → collection snapshot");

  const settingStyleSnapshot = await nextSnapshot(
    (callback, onError) => db.doc("settings/main").onSnapshot(callback, onError),
    (snapshot) => typeof snapshot.exists === "boolean",
    "nested settings/main document response",
  );
  console.log(`PASS adapter GET nested settings/main (exists=${settingStyleSnapshot.exists})`);

  await db.doc(`${collection}/${recordId}`).delete();
  const removed = await nextSnapshot(
    (callback, onError) => db.collection(collection).onSnapshot(callback, onError),
    (snapshot) => !snapshot.docs.some((doc) => doc.id === recordId),
    "deleted record removed from collection snapshot",
  );
  console.log(
    `PASS adapter DELETE record → collection snapshot (${removed.docs.length} records remain)`,
  );
} finally {
  await authenticatedFetch(`${apiBase}/collections/${encodeURIComponent(collection)}`, {
    method: "DELETE",
  }).catch(() => {});
}

console.log("Live frontend ↔ FastAPI ↔ PostgreSQL integration checks passed.");
