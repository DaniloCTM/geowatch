import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import { notice, notices, readAreas, readTitle } from "./water_cesan.mjs";

const cities = JSON.parse(await fs.readFile("src/cities.json", "utf8"));
const { list, pages } = JSON.parse(
  await fs.readFile("scripts/fixtures/cesan.json", "utf8"),
);
const server = (items = list, total = items.length) => {
  const asked = [];
  return {
    asked,
    load: async (url) => {
      asked.push(url);
      return url.includes("/wp-json/")
        ? {
            json: async () => items,
            headers: new Headers({ "x-wp-total": String(total) }),
          }
        : { text: async () => pages[url] };
    },
  };
};
const run = (options) => notices(cities, { wait: 0, ...options });

test("Cesan notices keep the place, the day and the neighborhoods as published", async () => {
  const { rows } = await run(server());
  assert.deepEqual(
    rows.map((r) => [r.place, r.city, r.day, r.kind, r.areas.length]),
    [
      ["Afonso Claudio", "3200102", "2026-12-28", "emergency", 21],
      ["Santa Luzia de Mantenópolis", null, "2026-12-27", "emergency", 1],
      ["Afonso Cláudio", "3200102", "2026-12-23", "emergency", 21],
    ],
  );
  assert.equal(rows[0].published, "2026-12-28T16:58:58Z");
  assert.equal(rows[0].areas[0], "Amancio Pimenta");
  assert.equal(rows[2].areas[0], "AMÂNCIO PIMENTA");
});

test("a district in a Cesan title is reported as a gap, not moved to a municipality", async () => {
  const { rows } = await run(server());
  assert.deepEqual(rows[1].missing, ["city"]);
  assert.deepEqual(rows[0].missing, []);
});

test("Cesan notices never state a return time that the provider did not give", async () => {
  for (const row of (await run(server())).rows)
    assert.deepEqual([row.starts, row.expected, row.restored], [null, null, null]);
});

test("a changed Cesan format shows up as missing fields", () => {
  const row = notice(
    { ...list[0], title: { rendered: "Aviso: 31/02/2026" }, date_gmt: "" },
    "<p>Texto novo</p>",
    cities,
  );
  assert.deepEqual(row.missing, [
    "kind",
    "published",
    "day",
    "place",
    "city",
    "areas",
  ]);
  assert.equal(readTitle("Aviso: 31/02/2026").day, null);
  assert.deepEqual(readAreas("Confira os bairros: Centro"), []);
});

test("an empty Cesan list is an answer and a truncated one is an error", async () => {
  assert.deepEqual((await run(server([]))).rows, []);
  await assert.rejects(run(server(list, 6)), /listed 3 of 6/);
});

test("a Cesan notice is requested again only after it changes", async () => {
  const before = (await run(server())).rows,
    edited = list.map((item, i) =>
      i ? item : { ...item, modified_gmt: "2026-12-28T18:00:00" },
    ),
    second = server(edited);
  const { rows } = await run({ ...second, before });
  assert.deepEqual(second.asked.slice(1), [list[0].link]);
  assert.equal(rows.length, 3);
});
