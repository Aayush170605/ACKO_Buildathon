// ClaimDesk ops app — static server on :3001
// Every /api/* request (and the /database page) is forwarded to the FastAPI backend (:8000), so the page
// talks to its own origin: no CORS issues whether you open localhost, 127.0.0.1
// or the machine's LAN address. Used when you run without Docker; in Docker, nginx does the same job.
const express = require("express");
const path = require("path");

const PORT = process.env.PORT || 3001;
const BACKEND = process.env.BACKEND_URL || "http://127.0.0.1:8000";

// the headers the pages and the API need from each other (login, and repeat-safe or conflict-safe changes)
const TO_API = ["Content-Type", "Authorization", "Idempotency-Key", "If-Match"];
const TO_PAGE = ["Content-Type", "WWW-Authenticate", "ETag"];

const app = express();
app.use(["/api", "/database"], express.raw({ type: "*/*", limit: "8mb" }));

app.use(["/api", "/database"], async (req, res) => {
  try {
    const hasBody = !["GET", "HEAD"].includes(req.method) && req.body && req.body.length;
    const upstream = await fetch(BACKEND + req.originalUrl, {
      method: req.method,
      headers: Object.fromEntries(TO_API.filter(h => req.get(h)).map(h => [h, req.get(h)])),
      body: hasBody ? req.body : undefined,
    });
    res.status(upstream.status);
    TO_PAGE.filter(h => upstream.headers.get(h)).forEach(h => res.set(h, upstream.headers.get(h)));
    res.send(Buffer.from(await upstream.arrayBuffer()));
  } catch (e) {
    res.status(502).json({ detail: "Our claims service isn't reachable right now. Please try again in a moment." });
  }
});

app.use("/server.js", (req, res) => res.sendStatus(404)); // not part of the page
app.get(["/admin", "/admin/"], (req, res) => res.redirect("/#admin")); // the Admin page is part of the ops app
app.use("/shared", express.static(path.join(__dirname, "../shared"))); // colours, icons and helpers of both pages
app.use(express.static(path.join(__dirname)));

// a body over 8 MB never reaches the API, so answer in the form the page can show
app.use((err, req, res, next) => {
  const tooBig = err.type === "entity.too.large";
  res.status(tooBig ? 413 : 500).json({ detail: tooBig ? "That file is too large. Please upload one of 5 MB or less." : "Something went wrong. Please try again." });
});

app.listen(PORT, () => console.log(`Ops app on http://localhost:${PORT} (API → ${BACKEND})`));
