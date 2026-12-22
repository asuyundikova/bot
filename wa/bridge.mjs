// WhatsApp-мост: связанное устройство (как WhatsApp на компьютере). Читает личные чаты.
// v12: в список групп попадают только те, где номер реально участник (группы, из которых удалили, WhatsApp оставляет в списке); v11: после отвязки (401) ключи удаляются — мост больше не подключается к WhatsApp до /wa_relink; v10: библиотека шифрования больше не печатает в журнал ключи сессий (объекты в console.* скрыты); v9: без привязки мост не запрашивает коды сам — только после /wa_relink (флаг relink-requested); v8: названия групп номера (t:'groups'); v7: каждая попытка привязки — с чистыми ключами и вариантом Chrome (остальные WhatsApp отклоняет); v6: сначала вариант Chrome (он проходит), 4 попытки, 401 до привязки не считается отвязкой; v5: второй номер (FU_WA_INSTANCE=2 -> data/wa2, FU_WA_PHONE2); v4: отправка файлов из data/materials (ответы агентам); служебные сообщения — в data/system.log; в Telegram только код/QR привязки
// Отправляет ТОЛЬКО то, что Аида подтвердила двумя нажатиями в Telegram (data/wa/outbox.jsonl), с лимитами.
// Не ставит «прочитано», не показывает «в сети», не трогает группы, не делает рассылок.
// Пишет сообщения и историю в data/wa/events.jsonl — их забирает Python (fu/wa_live.py).
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'
import makeWASocket, { Browsers, DisconnectReason, useMultiFileAuthState, fetchLatestWaWebVersion } from '@whiskeysockets/baileys'
import pino from 'pino'
import QRCode from 'qrcode'
import { toRecord, pnDigits, canSend, safeFiles, memberGroups } from './extract.mjs'

// libsignal печатает через console.info/warn/error целые объекты сессий с ключами — в журнал они попадать не должны.
for (const m of ['log', 'info', 'warn', 'error', 'debug']) {
  const orig = console[m].bind(console)
  console[m] = (...a) => orig(...a.map(x => (x && typeof x === 'object' && !(x instanceof Error)) ? '[object hidden]' : x))
}

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..')
loadEnv(path.join(ROOT, '.env'))
const INST = (process.env.FU_WA_INSTANCE || '').replace(/[^0-9]/g, '') // '' — основной номер, '2' — второй
const DATA = path.join(ROOT, 'data', 'wa' + INST)
const AUTH = path.join(DATA, 'auth')
const EVENTS = path.join(DATA, 'events.jsonl')
const PHONE = (process.env['FU_WA_PHONE' + INST] || '').replace(/\D/g, '')
const WHO = PHONE ? `+${PHONE}` : (INST ? `номер ${INST}` : 'основной номер')
const OUTBOX = path.join(DATA, 'outbox.jsonl')
const PAIR_MODE = process.env.FU_WA_PAIR || 'code' // code | qr
const MAX_PAIR = 4
// разные способы представиться: WhatsApp иногда сразу рвёт соединение (428) для одного и пускает другой
const BROWSERS = (process.env.FU_WA_BROWSER || 'ubuntu:Chrome').split(',').map(b => b.split(':'))
const SEND_STATE = path.join(DATA, 'send-state.json')
const SEND_CFG = { enabled: process.env.FU_WA_SEND === '1', minGapSec: 25, dailyMax: Number(process.env.FU_WA_SEND_DAILY || 40) }
const logger = pino({ level: process.env.FU_WA_LOG || 'warn' })
fs.mkdirSync(AUTH, { recursive: true })

function loadEnv (file) {
  if (!fs.existsSync(file)) return
  for (const line of fs.readFileSync(file, 'utf8').split('\n')) {
    const m = line.match(/^\s*([A-Z0-9_]+)\s*=\s*(.*)\s*$/)
    if (m && !(m[1] in process.env)) process.env[m[1]] = m[2].replace(/^["']|["']$/g, '')
  }
}

function syslog (text) {  // служебное — в журнал сервера, не в чат Аиды
  try { fs.appendFileSync(path.join(ROOT, 'data', 'system.log'), `${new Date().toISOString().slice(0, 16).replace('T', ' ')} wa${INST}: ${text.replace(/\n/g, ' | ')}\n`) } catch {}
}

function emit (rec) {
  fs.appendFileSync(EVENTS, JSON.stringify(INST ? { ...rec, inst: INST } : rec) + '\n')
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

async function tgPhoto (png, caption) {
  const token = process.env.FU_TG_TOKEN
  const chat = process.env.FU_TG_OWNER_ID
  if (!token || !chat || chat === '0') return console.log('[tg photo]', caption)
  const form = new FormData()
  form.append('chat_id', chat)
  form.append('caption', caption)
  form.append('photo', new Blob([png], { type: 'image/png' }), 'qr.png')
  const r = await fetch(`https://api.telegram.org/bot${token}/sendPhoto`, { method: 'POST', body: form })
  if (!r.ok) throw new Error('telegram ' + r.status)
}

let retry = 0
let pairAttempts = 0
let currentSock = null
let sending = false

function readJSON (f, d) { try { return JSON.parse(fs.readFileSync(f, 'utf8')) } catch { return d } }

async function drainOutbox () {
  if (sending || !currentSock || !fs.existsSync(OUTBOX)) return
  sending = true
  try {
    const st = readJSON(SEND_STATE, { offset: 0, sentRefs: [], lastAt: 0, day: '', count: 0 })
    const buf = fs.readFileSync(OUTBOX)
    if (st.offset > buf.length) st.offset = 0
    const rest = buf.subarray(st.offset).toString('utf8')
    const nl = rest.indexOf('\n')
    if (nl < 0) return
    const line = rest.slice(0, nl)
    let rec = null
    try { rec = JSON.parse(line) } catch {}
    const now = Math.floor(Date.now() / 1000)
    const chk = canSend(st, rec, now, SEND_CFG)
    if (chk.wait) return // ждём паузу между сообщениями
    st.offset += Buffer.byteLength(line, 'utf8') + 1
    if (!chk.ok) {
      if (!chk.skip) emit({ t: 'sent', ref: rec?.ref || '', ok: false, error: chk.reason, ts: now })
    } else {
      const jid = `${rec.phone}@s.whatsapp.net`
      try {
        const [exists] = await currentSock.onWhatsApp(jid)
        if (!exists?.exists) throw new Error('номера нет в WhatsApp')
        const to = exists.jid || jid
        for (const f of safeFiles(rec.files, path.join(ROOT, 'data', 'materials'), path)) { // файлы — только из папки материалов
          if (!fs.existsSync(f.path)) continue
          await currentSock.sendMessage(to, f.image ? { image: { url: f.path } } : { document: { url: f.path }, fileName: f.name, mimetype: f.mimetype })
          await new Promise(r => setTimeout(r, 1500))
        }
        const res = (rec.text || '').trim() ? await currentSock.sendMessage(to, { text: rec.text }) : null
        st.lastAt = now; st.day = chk.day; st.count = chk.today + 1
        st.sentRefs = [...(st.sentRefs || []), rec.ref].slice(-500)
        emit({ t: 'sent', ref: rec.ref, ok: true, id: res?.key?.id || '', ts: now })
        emit({ t: 'msg', kind: 'live', id: res?.key?.id || `out-${rec.ref}`, jid, phone: rec.phone, fromMe: true, ts: now, name: '', text: rec.text, via: 'bridge' })
      } catch (e) {
        emit({ t: 'sent', ref: rec.ref, ok: false, error: e.message, ts: now })
      }
    }
    fs.writeFileSync(SEND_STATE, JSON.stringify(st))
  } finally { sending = false }
}
setInterval(() => { drainOutbox().catch(e => console.error('outbox', e.message)) }, 3000)

// Только НАЗВАНИЯ групп, в которых состоит номер (сообщения групп не читаем): чтобы не просить «верните в группу» там, где Аида уже есть
async function reportGroups (sock) {
  try {
    if (sock !== currentSock) return
    const all = await sock.groupFetchAllParticipating()
    const { total, subjects } = memberGroups(all, sock.user)
    if (total && !subjects.length) { // не смогли определить участие — старый список не трогаем, чтобы не ошибиться в другую сторону
      syslog(`groups: ${total} в списке, участие не определилось — отметки не меняю`)
      return
    }
    emit({ t: 'groups', subjects, total, ts: Math.floor(Date.now() / 1000) })
  } catch (e) { syslog('groups: ' + e.message) }
}
setInterval(() => { if (currentSock) reportGroups(currentSock) }, 6 * 3600 * 1000)

let waVersion = null
const BROWSER_FILE = path.join(DATA, 'browser.json')
let regRetry = 0 // попытки переподключения привязанной сессии без сохранённого варианта
function savedBrowser () {
  try { return JSON.parse(fs.readFileSync(BROWSER_FILE, 'utf8')) } catch { return null }
}
function browserNow () {
  // привязанная сессия должна представляться ТЕМ ЖЕ вариантом, которым её привязали, иначе WhatsApp рвёт (428)
  const saved = savedBrowser()
  if (saved) return saved
  const idx = Math.max(pairAttempts, regRetry) % BROWSERS.length
  const [os, name] = BROWSERS[idx]
  return (Browsers[os] || Browsers.macOS)(name || 'Desktop')
}
let firstStart = true

async function start () {
  if (firstStart) {
    firstStart = false
    // остатки прошлых неудачных привязок мешают (код 428) — новая привязка начинается с чистого листа
    const credsFile = path.join(AUTH, 'creds.json')
    const registered = fs.existsSync(credsFile) && !!readJSON(credsFile, {}).registered
    const flag = path.join(DATA, 'relink-requested')
    if (!registered) {
      // Не привязан: коды привязки запрашиваем ТОЛЬКО когда Аида сама попросила (/wa_relink).
      // Попытки привязки «сами по себе» при каждом обновлении WhatsApp может счесть подозрительными.
      if (!fs.existsSync(flag)) {
        syslog('не привязан; жду /wa_relink — сам привязку не запрашиваю')
        process.exit(0)
      }
      try { fs.rmSync(flag) } catch {}
      fs.rmSync(AUTH, { recursive: true, force: true })
      fs.mkdirSync(AUTH, { recursive: true })
    }
  }
  if (!waVersion) {
    // актуальная версия WhatsApp Web: со старой (зашитой в библиотеку) сервер закрывает соединение
    try {
      const v = await fetchLatestWaWebVersion({ signal: AbortSignal.timeout(10000) })
      if (v?.version) waVersion = v.version
    } catch {}
    console.error('WA web version', waVersion ? waVersion.join('.') : 'bundled')
  }
  const { state, saveCreds } = await useMultiFileAuthState(AUTH)
  const sock = makeWASocket({
    ...(waVersion ? { version: waVersion } : {}),
    auth: state,
    logger,
    browser: browserNow(), // macOS:Desktop — так приходит полная история; при неудаче — следующий вариант
    syncFullHistory: true,
    markOnlineOnConnect: false, // не «в сети» — уведомления на телефоне продолжают приходить
    emitOwnEvents: false,
    generateHighQualityLinkPreview: false,
    getMessage: async () => undefined
  })
  sock.ev.on('creds.update', saveCreds)
  currentSock = null

  const resolvePn = async (lid) => {
    try { return (await sock.signalRepository?.lidMapping?.getPNForLID(lid)) || '' } catch { return '' }
  }

  let pairingAsked = false // на каждый новый сокет — новый код (раньше после первого кода мост больше не спрашивал)
  sock.ev.on('connection.update', async (u) => {
    const { connection, lastDisconnect, qr } = u
    if (qr && !state.creds.registered && !pairingAsked) {
      pairingAsked = true
      if (!PHONE && PAIR_MODE !== 'qr') {
        syslog('⚠️ WhatsApp-мост: впиши свой номер в .env как FU_WA_PHONE (цифрами, с кодом страны) и перезапусти мост.')
        process.exit(0)
      }
      let sentCode = false
      if (PAIR_MODE !== 'qr' && pairAttempts < MAX_PAIR - 1) { // последняя попытка — сразу QR
        try {
          await new Promise(r => setTimeout(r, 2000)) // сокет должен успеть установить соединение
          const code = await sock.requestPairingCode(PHONE)
          sentCode = true
          await tg(`🔗 <b>Привязка WhatsApp для ${WHO}</b> (попытка ${pairAttempts + 1} из ${MAX_PAIR})\nКод: <code>${code}</code>\n\n` +
            `На телефоне, в WhatsApp с номером ${WHO}: Настройки → Связанные устройства → Привязка устройства → ` +
            '«Привязать по номеру телефона» → введи код. Действует ~1 минуту.')
        } catch (e) {
          syslog('⚠️ Код привязки не получился (' + e.message + '), присылаю QR.')
        }
      }
      if (!sentCode) {
        try {
          const png = await QRCode.toBuffer(qr, { width: 512, margin: 2 })
          await tgPhoto(png, `🔗 Привязка WhatsApp для ${WHO}: на телефоне, в WhatsApp с этим номером → Связанные устройства → ` +
            'Привязка устройства → отсканируй этот QR (с экрана компьютера). Действует ~1 минуту.')
        } catch (e) { syslog('❌ Не получилось отправить QR: ' + e.message) }
      }
    }
    if (connection === 'open') {
      retry = 0
      pairAttempts = 0
      regRetry = 0
      if (!savedBrowser()) fs.writeFileSync(BROWSER_FILE, JSON.stringify(browserNow())) // запомнили вариант привязки
      currentSock = sock
      emit({ t: 'status', state: 'open', ts: Math.floor(Date.now() / 1000) })
      setTimeout(() => reportGroups(sock), 20000)
      await tg(`✅ WhatsApp ${WHO} подключён.`); syslog('✅ WhatsApp подключён. Читаю личные чаты; отправляю только то, что ты подтвердишь в боте.')
    }
    if (connection === 'close') {
      currentSock = null
      const err = lastDisconnect?.error
      const code = err?.output?.statusCode
      const why = (err?.message || '').slice(0, 160)
      emit({ t: 'status', state: 'close', code, error: why, registered: !!state.creds.registered, qr: !!pairingAsked, browser: browserNow()[0] + '/' + browserNow()[1], version: waVersion ? waVersion.join('.') : 'bundled', ts: Math.floor(Date.now() / 1000) })
      console.error(`connection closed: code=${code} registered=${!!state.creds.registered} qr_seen=${pairingAsked} browser=${browserNow().join('/')} ${why}`)
      if (code === DisconnectReason.loggedOut && state.creds.registered) { // до привязки 401 — просто неудачная попытка
        syslog('⚠️ WhatsApp отвязан (вышли из «Связанных устройств» или долго не было телефона). ' +
          'Чтобы привязать снова: /wa_relink в боте.')
        // ключи отвязанного устройства бесполезны: убираем, чтобы при следующих запусках мост к WhatsApp не стучался
        try { fs.rmSync(AUTH, { recursive: true, force: true }) } catch {}
        process.exit(0)
      }
      if (!state.creds.registered && code !== DisconnectReason.restartRequired) {
        // неудачная попытка оставляет «полупривязанные» ключи, и следующую WhatsApp отклоняет (401) — начинаем с чистых
        try { fs.rmSync(AUTH, { recursive: true, force: true }); fs.mkdirSync(AUTH, { recursive: true }) } catch {}
        pairAttempts++
        if (pairAttempts >= MAX_PAIR) {
          // не долбим серверы WhatsApp попытками — это само по себе повод для блокировки
          syslog(`⏸ WhatsApp не привязан после ${MAX_PAIR} попыток (код ${code}${why ? ': ' + why : ''}). ` +
            'Мост остановлен. Когда будешь с телефоном в руках — /wa_relink, код придёт сразу.')
          process.exit(0)
        }
      }
      if (state.creds.registered && !savedBrowser() && code === 428) regRetry++ // подбираем вариант привязки
      retry++
      const wait = code === DisconnectReason.restartRequired ? 1 : Math.min(300, 5 * 2 ** Math.min(retry, 6))
      if (retry === 5) syslog(`⚠️ WhatsApp-мост не может переподключиться (код ${code}${why ? ': ' + why : ''}), пробую дальше раз в ${wait} с.`)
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
