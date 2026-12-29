# Water supply notices in Espírito Santo

Can the notices of one Brazilian water provider be read into a plain, common format without guessing? This note tests that with [Cesan](https://www.cesan.com.br/_avisos_cesan/), the state provider in Espírito Santo, as one small step for [issue 50](https://github.com/Tokens4Humanity/geowatch/issues/50). The [survey of large providers](SOURCES.md#brazilian-water-notice-survey) counts it among the 11 that publish notices as text. The short answer: the place, the day and the neighborhoods can be read. The start and the return of supply cannot, because the notices read did not state them.

This is a research tool. The app does not import it, nothing is polled and the map is unchanged. Every figure below comes from one read on 28 December 2026.

## How to run it

```sh
node scripts/water_cesan.mjs
node --test scripts/water_cesan.test.mjs
```

[water_cesan.mjs](../scripts/water_cesan.mjs) asks for the list once, through the site's public WordPress route, and then opens one page per notice with three seconds between requests. The list gives the title, the publication time and the time of the last change, so a later read can skip the notices that did not change. The neighborhoods exist only in the page.

## What a notice gives

| Field | Where it comes from | In the 6 notices listed |
| --- | --- | --- |
| Published, modified | List, in UTC | 6 |
| Kind of work | Title. Only "emergencial" was seen | 6 |
| Day of the work | Title | 6 |
| Place, as written | Title | 6 |
| Municipality code | Place matched by full name to [cities.json](../src/cities.json) | 4 |
| Neighborhoods, as written | Page | 6, with 1 to 21 names |
| Start, expected return, confirmed return | Not stated | 0 |
| Words outside the usual text | Page | 0 |

All six were published on the day of the work itself. They repeat one text word for word, and only the place, the day and the list of neighborhoods change. The tool reads that text and nothing else.

## What the reader refuses to guess

* **A district is not a municipality.** Two titles name "Braço do Rio" and "Santa Luzia de Mantenópolis", which match no municipality by name. The code stays empty and the row says so in `missing`.
* **Neighborhood names are not joined to a map.** The same 21 neighborhoods of Afonso Cláudio appear with accents and capitals on 23 December and without them on 28 December. No boundary was matched.
* **Time passing does not mean that supply is back.** The return stays empty. A map would need to say "return not stated by the provider".
* **An empty list is not normal supply.** It only means that Cesan listed no notice when it was read.
* **New words are not interpreted.** A title with a date range, a cancellation or any other change gives no place and no day, and both appear in `missing`. Page text outside the usual one, such as a return time, is kept in `unread` as published. A person has to read it. If the title or the footer of the page is not found, `unread` is null and appears in `missing`. Two gaps remain. A few words without a full stop, a colon, a comma or a time, placed inside the list, would still pass as a neighborhood. Capitalized words added right after the place would pass as part of its name, without a municipality code.
* **A cut list is an error.** A list shorter than its own count stops the read.

## Before any live use

* **Permission.** The site's `robots.txt` allowed these addresses on 28 December 2026. The notice pages ask search engines not to index them. The links on the notices page led to a privacy policy and to no reuse terms. That is not permission, so ask Cesan first.
* **Coverage.** Cesan does not serve the whole state. Municipalities with their own provider would show no notice and must appear as not covered.
* **History.** The list held six notices, from 23 to 28 December. Whether Cesan removes older ones was not established.
