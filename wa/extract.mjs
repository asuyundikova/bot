// Чистые функции разбора сообщений (без сети) — их проверяют тесты.

const MEDIA = {
  imageMessage: '[фото]', videoMessage: '[видео]', audioMessage: '[голосовое]', documentMessage: '[документ]',
  stickerMessage: '[стикер]', locationMessage: '[локация]', liveLocationMessage: '[локация]',
  contactMessage: '[контакт]', contactsArrayMessage: '[контакты]', ptvMessage: '[видео]'
}
const SKIP = new Set(['protocolMessage', 'reactionMessage', 'senderKeyDistributionMessage', 'pollUpdateMessage',
  'keepInChatMessage', 'messageContextInfo', 'editedMessage', 'encReactionMessage'])

/** Раскрывает обёртки (ephemeral, viewOnce, documentWithCaption...). */
export function unwrap (m) {
  for (let i = 0; i < 5 && m; i++) {
    const inner = m.ephemeralMessage?.message || m.viewOnceMessage?.message || m.viewOnceMessageV2?.message ||
      m.viewOnceMessageV2Extension?.message || m.documentWithCaptionMessage?.message || m.editedMessage?.message
    if (!inner) break
    m = inner
  }
  return m
}

/** Текст сообщения для истории; null — служебное, не сохраняем. */
export function messageText (message) {
  const m = unwrap(message)
  if (!m) return null
  if (m.conversation) return m.conversation
  if (m.extendedTextMessage?.text) return m.extendedTextMessage.text
  for (const [k, label] of Object.entries(MEDIA)) {
    if (m[k]) {
      const cap = m[k].caption || m[k].fileName || m[k].displayName || ''
      return cap ? `${label} ${cap}` : label
    }
  }
  if (m.buttonsResponseMessage?.selectedDisplayText) return m.buttonsResponseMessage.selectedDisplayText
  if (m.listResponseMessage?.title) return m.listResponseMessage.title
  if (m.templateButtonReplyMessage?.selectedDisplayText) return m.templateButtonReplyMessage.selectedDisplayText
  const keys = Object.keys(m).filter(k => !SKIP.has(k))
  return keys.length ? '[сообщение]' : null
}

/** Только личные чаты: без групп, статусов, рассылок и каналов. */
export function isDirect (jid) {
  return typeof jid === 'string' && (jid.endsWith('@s.whatsapp.net') || jid.endsWith('@lid'))
}

export function pnDigits (jid) {
  if (typeof jid !== 'string' || !jid.endsWith('@s.whatsapp.net')) return ''
  return jid.split('@')[0].split(':')[0]
}

export function toSeconds (ts) {
  if (ts == null) return 0
  if (typeof ts === 'number') return ts
  if (typeof ts === 'object' && 'low' in ts) return (ts.high >>> 0) * 4294967296 + (ts.low >>> 0)
  return Number(ts) || 0
}

/** Сообщение Baileys -> запись для Python. resolvePn(jid) -> телефон для @lid (может вернуть ''). */
export async function toRecord (msg, kind, resolvePn) {
  const key = msg.key || {}
  const jid = key.remoteJid
  if (!isDirect(jid)) return null
  const text = messageText(msg.message)
  if (text == null) return null
  let phone = pnDigits(jid) || pnDigits(key.remoteJidAlt)
  if (!phone && jid.endsWith('@lid') && resolvePn) phone = pnDigits(await resolvePn(jid)) || ''
  return {
    t: 'msg', kind, id: key.id, jid, phone, fromMe: !!key.fromMe,
    ts: toSeconds(msg.messageTimestamp), name: key.fromMe ? '' : (msg.pushName || ''), text
  }
}

/** Лимиты отправки: одно сообщение не чаще minGapSec, не больше dailyMax в сутки, только свежие одобрения. */
export function canSend (state, rec, nowSec, cfg = {}) {
  const minGap = cfg.minGapSec ?? 25
  const dailyMax = cfg.dailyMax ?? 40
  const maxAge = cfg.maxApprovalAgeSec ?? 1800
  if (!cfg.enabled) return { ok: false, reason: 'отправка выключена (FU_WA_SEND=0)' }
  const hasFiles = Array.isArray(rec?.files) && rec.files.length > 0
  if (!rec || !/^\d{8,15}$/.test(rec.phone || '') || (!(rec.text || '').trim() && !hasFiles)) return { ok: false, reason: 'пустой номер или текст' }
  if (state.sentRefs?.includes(rec.ref)) return { ok: false, reason: 'уже отправлено', skip: true }
  if (nowSec - (rec.approved_at || 0) > maxAge) return { ok: false, reason: 'одобрение устарело (больше 30 мин)' }
  const day = new Date(nowSec * 1000).toISOString().slice(0, 10)
  const today = state.day === day ? state.count : 0
  if (today >= dailyMax) return { ok: false, reason: `дневной лимит ${dailyMax}` }
  const wait = (state.lastAt || 0) + minGap - nowSec
  if (wait > 0) return { ok: false, wait }
  return { ok: true, day, today }
}

/** Файлы для отправки: только из папки материалов на сервере, не больше 5. */
export function safeFiles (files, materialsDir, pathMod) {
  const out = []
  for (const f of (files || []).slice(0, 5)) {
    const p = pathMod.resolve(String(f.path || ''))
    if (!p.startsWith(pathMod.resolve(materialsDir) + pathMod.sep)) continue
    const ext = pathMod.extname(p).toLowerCase()
    const image = ['.jpg', '.jpeg', '.png', '.webp'].includes(ext)
    out.push({ path: p, name: f.name || pathMod.basename(p), image, mimetype: ext === '.pdf' ? 'application/pdf' : 'application/octet-stream' })
  }
  return out
}

// Группы, где номер действительно участник. WhatsApp оставляет в списке и группы, из которых номер удалён:
// у таких в participants нашего номера нет (или список пуст).
export function memberGroups (all, me) {
  const user = j => String(j || '').split('@')[0].split(':')[0]
  const mine = new Set([me?.id, me?.lid, me?.phoneNumber].map(user).filter(Boolean))
  const groups = Object.values(all || {}).filter(g => g && g.subject)
  const member = groups.filter(g => (g.participants || []).some(p =>
    [p.id, p.lid, p.phoneNumber, p.jid].some(x => x && mine.has(user(x)))))
  return { total: groups.length, subjects: member.map(g => g.subject) }
}
