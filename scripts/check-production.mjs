// Confirm both resources before running migrations. No DNS or billing access needed.
const { CLOUDFLARE_API_TOKEN: token, CLOUDFLARE_ACCOUNT_ID: account, GEOWATCH_DATABASE_ID: db } = process.env;
if (!token) throw Error("Set CLOUDFLARE_API_TOKEN in the production environment and retry this job.");
if (!/^[a-f0-9]{32}$/.test(account ?? "") || !/^[a-f0-9-]{36}$/.test(db ?? ""))
  throw Error("Check the production account and database IDs.");

async function get(path) {
  const response = await fetch("https://api.cloudflare.com/client/v4/accounts/" + account + path, {
    headers: { Authorization: "Bearer " + token },
    redirect: "error",
    signal: AbortSignal.timeout(20000),
  });
  if (!response.ok) throw Error("Cloudflare preflight failed with HTTP " + response.status);
  const { success, result } = await response.json();
  if (!success) throw Error("Cloudflare could not verify the production target.");
  return result;
}

const domains = await get("/workers/domains?hostname=geowatch.cc");
if (!domains.some(d => d.hostname === "geowatch.cc" && d.service === "geowatch" && d.environment === "production"))
  throw Error("geowatch.cc is not attached to the production geowatch Worker.");
const database = await get("/d1/database/" + db);
if (database.name !== "geowatch" || database.uuid !== db)
  throw Error("The D1 database does not match geowatch.");
console.log("Verified the production Worker, domain and database.");
