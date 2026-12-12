// ClaimDesk customer app — static server on :3000
// Every /api/* request (and the /database page) is forwarded to the FastAPI backend (:8000), so the page
// talks to its own origin: no CORS issues whether you open localhost, 127.0.0.1
// or the machine's LAN address, and all reads/writes still land in claims.db.
const express = require("express");
const path = require("path");

const PORT = process.env.PORT || 3000;
const BACKEND = process.env.BACKEND_URL || "http://127.0.0.1:8000";

const app = express();
app.use(["/api", "/database"], express.raw({ type: "*/*", limit: "8mb" }));

app.use(["/api", "/database"], async (req, res) => {
  try {
    const hasBody = !["GET", "HEAD"].includes(req.method) && req.body && req.body.length;
    const upstream = await fetch(BACKEND + req.originalUrl, {
      method: req.method,
      headers: { "Content-Type": req.get("Content-Type") || "application/json" },
      body: hasBody ? req.body : undefined,
    });
    res.status(upstream.status);
    res.set("Content-Type", upstream.headers.get("content-type") || "application/json");
    res.send(Buffer.from(await upstream.arrayBuffer()));
  } catch (e) {
    res.status(502).json({ detail: "Our claims service isn't reachable right now. Please try again in a moment." });
  }
});

app.use(express.static(path.join(__dirname)));

app.listen(PORT, () => console.log(`Customer app on http://localhost:${PORT} (API → ${BACKEND})`));
