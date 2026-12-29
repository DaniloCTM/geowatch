// Reads the public water supply notices of one Brazilian provider, Cesan, into a
// plain common format. This is a research tool: the app does not import it.
// Usage: node scripts/water_cesan.mjs   (see docs/WATER_CESAN.md)
import fs from "node:fs";
import { pathToFileURL } from "node:url";

const site = "https://www.cesan.com.br/";
const list =
  site +
  "wp-json/wp/v2/_avisos_cesan?per_page=100&_fields=id,date_gmt,modified_gmt,link,title";
const pause = 3000;

const named = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: " " };
const text = (html) =>
  html
    .replace(/<[^>]*>/g, "")
    .replace(/&#(x?)([0-9a-f]+);/gi, (_, hex, n) =>
      String.fromCodePoint(parseInt(n, hex ? 16 : 10)),
    )
    .replace(/&([a-z]+);/g, (whole, name) => named[name] ?? whole)
    .replace(/\s+/g, " ")
    .trim();
const fold = (s) =>
  s
    .toLowerCase()
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .replace(/[^a-z0-9]/g, "");

// The title carries the place and the day of the work. Both stay null when
// the wording changes, so that a new format shows up as a gap, not as a guess.
function readTitle(title) {
  const place = title.match(
    /\bpara bairros d[aeo]s? (.+?),? (?:nesta|neste|no dia)\b/i,
  )?.[1];
  const date = title.match(/\b(\d\d)\/(\d\d)\/(\d{4})\b/);
  let day = date ? `${date[3]}-${date[2]}-${date[1]}` : null;
  if (day && new Date(day + "T00:00:00Z").toJSON()?.slice(0, 10) !== day)
    day = null;
  return {
    place: place ?? null,
    day,
    kind: /\bemergencial\b/i.test(title) ? "emergency" : null,
  };
}

// The neighborhoods exist only in the page: one per line, after a fixed heading.
function readAreas(html) {
  const block = html.match(
    /Confira os bairros:?\s*(?:<\/strong>)?([\s\S]*?)<\/div>/i,
  )?.[1];
  if (!block) return [];
  const names = block.split(/<br\s*\/?>|<\/p>|<\/li>/i).map(text);
  return [...new Set(names.filter(Boolean))];
}

// Match a place to a municipality of the state by its full name only. A notice
// may name a district instead, and a district is not turned into its municipality.
function cityCode(place, cities) {
  if (!place) return null;
  const found = Object.entries(cities).filter(
    ([code, row]) => code.startsWith("32") && fold(row[0]) === fold(place),
  );
  return found.length === 1 ? found[0][0] : null;
}

const utc = (s) => (/^\d{4}(-\d\d){2}T(\d\d:){2}\d\d$/.test(s) ? s + "Z" : null);

function notice(item, html, cities) {
  const title = text(item.title.rendered),
    { place, day, kind } = readTitle(title),
    areas = readAreas(html);
  const row = {
    provider: "Cesan",
    state: "ES",
    id: item.id,
    url: item.link,
    title,
    kind,
    published: utc(item.date_gmt),
    modified: utc(item.modified_gmt),
    day,
    place,
    city: cityCode(place, cities),
    areas,
    // Cesan did not state any of these in the notices read. They stay null
    // until the provider says so. Time passing never means supply is back.
    starts: null,
    expected: null,
    restored: null,
  };
  row.missing = ["kind", "published", "day", "place", "city"].filter(
    (key) => row[key] === null,
  );
  if (!areas.length) row.missing.push("areas");
  return row;
}

async function get(url) {
  const res = await fetch(url, {
    signal: AbortSignal.timeout(30000),
    headers: {
      "User-Agent": "Geowatch (https://github.com/Tokens4Humanity/geowatch)",
    },
  });
  if (!res.ok) throw Error(`${url} answered ${res.status}`);
  return res;
}

// One request for the list and one per notice, spaced out. Pass the rows of an
// earlier read to skip the notices that have not changed since.
async function notices(cities, { before = [], load = get, wait = pause } = {}) {
  const res = await load(list),
    items = await res.json(),
    total = Number(res.headers.get("x-wp-total") ?? NaN);
  if (!Array.isArray(items)) throw Error("Cesan list is not an array");
  // An empty list is a valid answer. A list shorter than its own count is not.
  if (total !== items.length)
    throw Error(`Cesan listed ${items.length} of ${total} notices`);
  const known = new Map(before.map((row) => [row.id, row])),
    rows = [];
  for (const item of items) {
    if (!item.link?.startsWith(site + "_avisos_cesan/"))
      throw Error("Unexpected notice address");
    const old = known.get(item.id);
    if (old?.modified && old.modified === utc(item.modified_gmt)) {
      rows.push(old);
      continue;
    }
    await new Promise((done) => setTimeout(done, wait));
    rows.push(notice(item, await (await load(item.link)).text(), cities));
  }
  return { at: new Date().toISOString(), source: list, rows };
}

export { notice, notices, readAreas, readTitle };

if (import.meta.url === pathToFileURL(process.argv[1] ?? "").href) {
  const cities = JSON.parse(
    fs.readFileSync(new URL("../src/cities.json", import.meta.url), "utf8"),
  );
  console.log(JSON.stringify(await notices(cities), null, 2));
}
