import { Spectrum } from "spectrum-ts";
import { imessage } from "spectrum-ts/providers/imessage";
import { terminal } from "spectrum-ts/providers/terminal";

const BACKEND_URL = process.env.BACKEND_URL ?? "http://localhost:8000";
const PROJECT_ID = process.env.PROJECT_ID ?? "";
const PROJECT_SECRET = process.env.PROJECT_SECRET ?? "";

if (!PROJECT_ID || !PROJECT_SECRET) {
  console.error("Missing PROJECT_ID or PROJECT_SECRET in environment");
  process.exit(1);
}

const providers = [
  imessage.config(),
  terminal.config(), // for local testing without iMessage
];

const app = await Spectrum({
  projectId: PROJECT_ID,
  projectSecret: PROJECT_SECRET,
  providers,
});

console.log("TravelBot is live on iMessage ✈️");

for await (const [space, message] of app.messages) {
  if (message.content.type !== "text") continue;

  const query = message.content.text.trim();
  if (!query) continue;

  await space.responding(async () => {
    try {
      const res = await fetch(`${BACKEND_URL}/search`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ query, sender: message.sender.id }),
      });

      if (!res.ok) {
        await message.reply(
          "Sorry, I ran into an issue finding travel options. Try again in a moment!"
        );
        return;
      }

      const data = (await res.json()) as { answer: string; flights_found: number };

      const footer =
        data.flights_found > 0
          ? `\n\n📊 Searched ${data.flights_found} Skiplagged flight options`
          : "";

      await message.reply(data.answer + footer);
    } catch (err) {
      console.error("Backend call failed:", err);
      await message.reply(
        "Something went wrong on my end — please try again!"
      );
    }
  });
}
