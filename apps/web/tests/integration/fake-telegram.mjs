/**
 * Stand-in for the Telegram Bot API used ONLY by the integration suite.
 *
 * The real API process is pointed here with TELEGRAM_API_BASE_URL, so the
 * genuine Telegram client code (HTTP, envelope validation, delivery
 * bookkeeping) runs, but nothing ever reaches api.telegram.org. Messages are
 * recorded in memory and can be read at GET /__sent.
 */
import { createServer } from "node:http";

const port = Number(process.env.FAKE_TELEGRAM_PORT ?? 4021);
const sent = [];
let nextId = 1000;

function reply(res, status, body) {
  res.writeHead(status, { "Content-Type": "application/json" });
  res.end(JSON.stringify(body));
}

createServer((req, res) => {
  let raw = "";
  req.on("data", (chunk) => (raw += chunk));
  req.on("end", () => {
    if (req.method === "GET" && req.url === "/__health") return reply(res, 200, { ok: true });
    if (req.method === "GET" && req.url === "/__sent") return reply(res, 200, sent);
    const match = /^\/bot[^/]+\/(\w+)$/.exec(req.url ?? "");
    if (req.method !== "POST" || !match) return reply(res, 404, { ok: false, error_code: 404 });
    const payload = raw ? JSON.parse(raw) : {};
    switch (match[1]) {
      case "sendMessage": {
        const message_id = nextId++;
        const { chat_id, text, reply_markup } = payload;
        sent.push({ chat_id, text, message_id, reply_markup });
        return reply(res, 200, {
          ok: true,
          result: { message_id, chat: { id: payload.chat_id }, date: 0 },
        });
      }
      case "answerCallbackQuery":
        return reply(res, 200, { ok: true, result: true });
      case "getMe":
        return reply(res, 200, {
          ok: true,
          result: { id: 1, is_bot: true, username: "screed_integration_bot" },
        });
      default:
        return reply(res, 400, { ok: false, error_code: 400, description: "unsupported" });
    }
  });
}).listen(port, "127.0.0.1");
