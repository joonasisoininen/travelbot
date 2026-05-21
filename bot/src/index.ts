import { IMessageSDK } from '@photon-ai/imessage-kit'
import { createServer } from 'node:http'

const BACKEND = process.env.BACKEND_URL ?? 'http://localhost:8000'
const sdk = new IMessageSDK()

await sdk.startWatching({
  onDirectMessage: async (msg) => {
    if (msg.isFromMe) return
    if (!msg.text?.trim()) return  // tapbacks, stickers, attachments — skip

    // chatId is the stable conversation identifier; fall back to participant address
    const replyTo = msg.chatId ?? msg.participant
    if (!replyTo) return

    console.log(`[TravelBot] message from ${msg.participant}: ${msg.text}`)

    try {
      // Instant ack — shows bot is alive before the pipeline runs (~10s)
      await sdk.send({ to: replyTo, text: 'Finding the best flights for you... ✈️' })

      const res = await fetch(`${BACKEND}/search`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ query: msg.text, sender: msg.participant }),
      })

      if (!res.ok) throw new Error(`Backend returned ${res.status}`)

      const { answer } = (await res.json()) as { answer: string }

      await sdk.send({ to: replyTo, text: answer })
      console.log(`[TravelBot] replied to ${msg.participant}`)
    } catch (err) {
      console.error('[TravelBot] error handling message:', err)
      try {
        await sdk.send({ to: replyTo, text: 'Something went wrong — try again in a moment.' })
      } catch {}
    }
  },

  onError: (err) => {
    console.error('[TravelBot] watcher error:', err)
  },
})

console.log('TravelBot ready ✈️  — watching for iMessages')

// HTTP server so the Python backend can POST replies via /send
// Body: { chatId: string, text: string }
const BOT_PORT = parseInt(process.env.BOT_PORT ?? '3001')
const server = createServer(async (req, res) => {
  const url = new URL(req.url!, `http://localhost`)
  if (req.method === 'POST' && url.pathname === '/send') {
    const chunks: Buffer[] = []
    for await (const chunk of req) chunks.push(chunk as Buffer)
    const { chatId, text } = JSON.parse(Buffer.concat(chunks).toString()) as { chatId: string; text: string }
    if (!chatId || !text) { res.writeHead(400); res.end('missing chatId or text'); return }
    await sdk.send({ to: chatId, text })
    res.writeHead(200); res.end('ok')
    return
  }
  res.writeHead(404); res.end('not found')
})
server.listen(BOT_PORT)
console.log(`[TravelBot] /send server listening on :${BOT_PORT}`)
