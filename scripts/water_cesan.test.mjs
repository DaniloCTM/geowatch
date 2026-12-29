import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs/promises";
import { notice, notices, readPage, readTitle } from "./water_cesan.mjs";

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
  assert.deepEqual(rows.map((r) => r.unread), [[], [], []]);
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
  assert.deepEqual(readPage("Confira os bairros: Centro", ""), {
    areas: [],
    unread: [],
  });
});

const usual = list[0].title.rendered;
const page = pages[list[0].link];
const read = (title, html = page) =>
  notice({ ...list[0], title: { rendered: title } }, html, cities);

test("a Cesan title with other words gives no place, day or kind", () => {
  for (const title of [
    `CANCELADA: ${usual}`,
    `${usual}. Abastecimento normalizado`,
    usual.replace("segunda-feira, 28/12/2026", "semana, de 27 a 29/12/2026"),
    usual.replace("28/12/2026", "28/12/2026 e 29/12/2026"),
    usual.replace("28/12/2026", "31/02/2026"),
    usual.replace("emergencial", "programada"),
  ]) {
    const row = read(title);
    assert.deepEqual([row.place, row.day, row.kind], [null, null, null], title);
    assert.deepEqual(row.missing, ["kind", "day", "place", "city"], title);
    assert.equal(row.title, title);
  }
});

test("words outside the usual Cesan text are kept apart, not read as neighborhoods", () => {
  const names = read(usual).areas;
  for (const words of [
    "O abastecimento será retomado às 18h.",
    "Previsão de normalização: 18h de 28/12/2026.",
    "Dúvidas, ligue 115.",
  ])
    for (const html of [
      page.replace("<p><strong>Confira", `<p>${words}</p><p><strong>Confira`),
      page.replace("Vila Nova</p>", `Vila Nova</p><p>${words}</p>`),
      page.replace("Vila Nova</p>", `Vila Nova<br>\n${words}</p>`),
    ]) {
      const row = read(usual, html);
      assert.deepEqual([row.areas, row.unread], [names, [words]]);
      assert.equal(row.expected, null);
    }
});

test("a Cesan list written in another way is not split by guessing", () => {
  const html = page.replace("Bela Vista<br>", "Bela Vista, Centro e Grama<br>");
  assert.deepEqual(read(usual, html).unread, ["Bela Vista, Centro e Grama"]);
  const renamed = page.replace("Confira os bairros:", "Bairros de hoje:");
  assert.deepEqual(read(usual, renamed).missing, ["areas"]);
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
