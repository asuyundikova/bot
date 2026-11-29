// WhatsApp-мост ТОЛЬКО НА ЧТЕНИЕ: связанное устройство (как WhatsApp на компьютере).
// Ничего не отправляет, не ставит «прочитано», не показывает «в сети», не трогает группы.
// Пишет сообщения и историю в data/wa/events.jsonl — их забирает Python (fu/wa_live.py).
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import makeWASocket, { Browsers, DisconnectReason, useMultiFileAuthState } from '@whiskeysockets/baileys'
import pino from 'pino'
import { toRecord, pnDigits } from './extract.mjs'

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
loadEnv(path.join(ROOT, '.env'))
const DATA = path.join(ROOT, 'data', 'wa')
const AUTH = path.join(DATA, 'auth')
const EVENTS = path.join(DATA, 'events.jsonl')
const PHONE = (process.env.FU_WA_PHONE || '').replace(/\D/g, '')
const logger = pino({ level: process.env.FU_WA_LOG || 'warn' })
fs.mkdirSync(AUTH, { recursive: true })

function loadEnv (file) {
  if (!fs.existsSync(file)) return
  for (const line of fs.readFileSync(file, 'utf8').split('\n')) {
    const m = line.match(/^\s*([A-Z0-9_]+)\s*=\s*(.*)\s*$/)
    if (m && !(m[1] in process.env)) process.env[m[1]] = m[2].replace(/^["']|["']$/g, '')
  }
}

function emit (rec) {
  fs.appendFileSync(EVENTS, JSON.stringify(rec) + '\n')
}

async function tg (text) {
  const token = process.env.FU_TG_TOKEN
  const chat = process.env.FU_TG_OWNER_ID
  if (!token || !chat || chat === '0') return console.log('[tg]', text)
  try {
    await fetch(`https://api.telegram.org/bot${token}/sendMessage`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ chat_id: chat, text, parse_mode: 'HTML' })
    })
  } catch (e) { console.error('telegram', e.message) }
}

let retry = 0
let pairingRequested = false

async function start () {
  const { state, saveCreds } = await useMultiFileAuthState(AUTH)
  const sock = makeWASocket({
    auth: state,
    logger,
    browser: Browsers.macOS('Desktop'), // как WhatsApp на Mac — так приходит полная история
    syncFullHistory: true,
    markOnlineOnConnect: false, // не «в сети» — уведомления на телефоне продолжают приходить
    emitOwnEvents: false,
    generateHighQualityLinkPreview: false,
    getMessage: async () => undefined
  })
  sock.ev.on('creds.update', saveCreds)

  const resolvePn = async (lid) => {
    try { return (await sock.signalRepository?.lidMapping?.getPNForLID(lid)) || '' } catch { return '' }
  }

  sock.ev.on('connection.update', async (u) => {
    const { connection, lastDisconnect, qr } = u
    if (qr && !state.creds.registered && !pairingRequested) {
      if (!PHONE) {
        await tg('⚠️ WhatsApp-мост: впиши свой номер в .env как FU_WA_PHONE (цифрами, с кодом страны) и перезапусти мост.')
        process.exit(0)
      }
      pairingRequested = true
      try {
        const code = await sock.requestPairingCode(PHONE)
        await tg(`🔗 <b>Привязка WhatsApp</b>\nКод: <code>${code}</code>\n\nНа телефоне: WhatsApp Business → ⋮/Настройки → ` +
          'Связанные устройства → Привязка устройства → «Привязать по номеру телефона» → введи код.\nКод действует пару минут.')
      } catch (e) {
        pairingRequested = false
        await tg('❌ Не получилось запросить код привязки: ' + e.message)
      }
    }
    if (connection === 'open') {
      retry = 0
      emit({ t: 'status', state: 'open', ts: Math.floor(Date.now() / 1000) })
      await tg('✅ WhatsApp подключён (только чтение). Сообщения и история пойдут в систему follow-up.')
    }
    if (connection === 'close') {
      const code = lastDisconnect?.error?.output?.statusCode
      emit({ t: 'status', state: 'close', code, ts: Math.floor(Date.now() / 1000) })
      if (code === DisconnectReason.loggedOut) {
        await tg('⚠️ WhatsApp отвязан (вышли из «Связанных устройств» или долго не было телефона). ' +
          'Чтобы привязать снова: /wa_relink в боте.')
        process.exit(0)
      }
      retry++
      const wait = Math.min(300, 5 * 2 ** Math.min(retry, 6))
      if (retry === 5) await tg(`⚠️ WhatsApp-мост не может переподключиться (код ${code}), пробую дальше раз в ${wait} с.`)
      setTimeout(() => start().catch(fatal), wait * 1000)
    }
  })

  sock.ev.on('lid-mapping.update', (m) => {
    for (const x of [].concat(m || [])) if (x?.lid && x?.pn) emit({ t: 'lid', lid: x.lid, phone: pnDigits(x.pn) })
  })

  sock.ev.on('messaging-history.set', async ({ messages, contacts, lidPnMappings, isLatest, progress }) => {
    for (const x of lidPnMappings || []) if (x?.lid && x?.pn) emit({ t: 'lid', lid: x.lid, phone: pnDigits(x.pn) })
    for (const c of contacts || []) {
      const phone = pnDigits(c.id) || pnDigits(c.phoneNumber)
      if (phone || c.lid) emit({ t: 'contact', phone, lid: c.lid || (c.id?.endsWith('@lid') ? c.id : ''), name: c.name || c.notify || c.verifiedName || '' })
    }
    let n = 0
    for (const m of messages || []) {
      const rec = await toRecord(m, 'history', resolvePn)
      if (rec) { emit(rec); n++ }
    }
    emit({ t: 'history', count: n, isLatest: !!isLatest, progress: progress ?? null, ts: Math.floor(Date.now() / 1000) })
  })

  sock.ev.on('contacts.upsert', (list) => {
    for (const c of list || []) {
      const phone = pnDigits(c.id) || pnDigits(c.phoneNumber)
      if (phone) emit({ t: 'contact', phone, lid: c.lid || '', name: c.name || c.notify || '' })
    }
  })

  sock.ev.on('messages.upsert', async ({ messages, type }) => {
    for (const m of messages || []) {
      const rec = await toRecord(m, type === 'notify' ? 'live' : 'append', resolvePn)
      if (rec) emit(rec)
    }
  })
}

function fatal (e) {
  console.error(e)
  process.exit(1)
}

start().catch(fatal)
