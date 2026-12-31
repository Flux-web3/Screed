import { createHmac } from "node:crypto";

import type { Page } from "@playwright/test";

import { API_PORT, INTEGRATION_API_ENV, TELEGRAM_PORT } from "../../playwright.integration.config";

/** What the Mini App gets from Telegram: signed with the suite's own bot token, checked by the real API. */
export function initData(telegramId: number): string {
  const fields: Record<string, string> = {
    auth_date: String(Math.floor(Date.now() / 1000)),
    query_id: "integration",
    user: JSON.stringify({ id: telegramId, first_name: "Synthetic" }),
  };
  const key = createHmac("sha256", "WebAppData")
    .update(INTEGRATION_API_ENV.TELEGRAM_BOT_TOKEN)
    .digest();
  const text = Object.keys(fields)
    .sort()
    .map((name) => `${name}=${fields[name]}`)
    .join("\n");
  const hash = createHmac("sha256", key).update(text).digest("hex");
  return new URLSearchParams({ ...fields, hash }).toString();
}

type Button = { text: string; callback_data?: string; web_app?: { url: string } };
type Sent = { chat_id: number; text: string; reply_markup?: { inline_keyboard: Button[][] } };

/** A person in Telegram, talking to the real bot code through the real webhook. */
export class TelegramUser {
  readonly id = 800_000 + Math.floor(Math.random() * 90_000);
  private updates = this.id * 100;

  constructor(private readonly page: Page) {}

  private async update(content: Record<string, unknown>) {
    const response = await this.page.request.post(
      `http://127.0.0.1:${API_PORT}/v1/telegram/webhook`,
      {
        headers: { "X-Telegram-Bot-Api-Secret-Token": INTEGRATION_API_ENV.TELEGRAM_WEBHOOK_SECRET },
        data: { update_id: ++this.updates, ...content },
      },
    );
    if (response.status() !== 200) throw new Error(`webhook answered ${response.status()}`);
  }

  private readonly from = { id: this.id, is_bot: false, first_name: "Synthetic" };
  private readonly message = { message_id: 1, date: 0, chat: { id: this.id, type: "private" } };

  /** Sends a message and returns the bot's answer. */
  say(text: string): Promise<Sent> {
    return this.answerTo({ message: { ...this.message, from: this.from, text } });
  }

  press(button: Button): Promise<Sent> {
    return this.answerTo({
      callback_query: {
        id: String(this.updates),
        from: this.from,
        message: this.message,
        data: button.callback_data,
      },
    });
  }

  private async answers(): Promise<Sent[]> {
    const response = await this.page.request.get(`http://127.0.0.1:${TELEGRAM_PORT}/__sent`);
    return ((await response.json()) as Sent[]).filter((sent) => sent.chat_id === this.id);
  }

  /** The bot answers after it has accepted the update, so the answer is waited for. */
  private async answerTo(content: Record<string, unknown>): Promise<Sent> {
    const before = (await this.answers()).length;
    await this.update(content);
    for (let tries = 0; tries < 100; tries++) {
      const now = await this.answers();
      if (now.length > before) return now.at(-1)!;
      await new Promise((resolve) => setTimeout(resolve, 50));
    }
    throw new Error("the bot did not answer");
  }
}

export function button(sent: Sent, text: string | RegExp): Button {
  const all = sent.reply_markup?.inline_keyboard.flat() ?? [];
  const found = all.find((one) =>
    text instanceof RegExp ? text.test(one.text) : one.text === text,
  );
  if (!found) throw new Error(`no button ${text} in ${JSON.stringify(sent)}`);
  return found;
}

/** Every page of this browser context is inside Telegram, as this user. */
export async function insideTelegram(page: Page, telegramId: number) {
  await page.route("https://telegram.org/**", (route) => route.abort());
  await page.addInitScript((raw) => {
    const nothing = () => {};
    const back = { show: nothing, hide: nothing, onClick: nothing, offClick: nothing };
    (window as unknown as { Telegram: unknown }).Telegram = {
      WebApp: {
        initData: raw,
        ready: nothing,
        expand: nothing,
        onEvent: nothing,
        BackButton: back,
      },
    };
  }, initData(telegramId));
}
