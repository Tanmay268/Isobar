// Client for the local Isobar API.

export class ApiError extends Error {
  constructor(message, field = "", status = 0) {
    super(message);
    this.field = field;
    this.status = status;
  }
}

async function request(method, path, body) {
  let response;
  try {
    response = await fetch(path, {
      method,
      headers: body === undefined ? {} : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("The Isobar server did not answer. Check that it is still running.");
  }
  const type = response.headers.get("Content-Type") || "";
  const data = type.includes("json") ? await response.json() : await response.text();
  if (!response.ok) {
    const e = data && data.error ? data.error : {};
    throw new ApiError(e.message || `The server returned status ${response.status}.`, e.field || "", response.status);
  }
  return data;
}

export const api = {
  get: (path) => request("GET", path),
  post: (path, body) => request("POST", path, body || {}),
};

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

/** Start a job and poll until it finishes. `onUpdate` receives each status. Returns the final status. */
export async function runJob(startPath, body, onUpdate) {
  const { job } = await api.post(startPath, body);
  let failures = 0;
  for (;;) {
    let status;
    try {
      status = await api.get(`/api/jobs/${job}`);
      failures = 0;
    } catch (err) {
      if (++failures > 5) throw err;
      await sleep(600);
      continue;
    }
    if (onUpdate) onUpdate(status);
    if (status.status === "error") throw new ApiError(status.error || "The job failed.");
    if (status.status === "done") return status;
    await sleep(status.seconds < 3 ? 250 : 500);
  }
}

let metaPromise = null;
/** Engine facts and form choices. Fetched once. */
export function getMeta() {
  if (!metaPromise) metaPromise = api.get("/api/meta");
  return metaPromise;
}
