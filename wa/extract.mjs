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
