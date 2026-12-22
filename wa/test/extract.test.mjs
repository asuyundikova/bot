import { test } from 'node:test'
import assert from 'node:assert/strict'
import { messageText, toRecord, isDirect, toSeconds } from '../extract.mjs'
import { memberGroups as _mg } from '../extract.mjs'

test('text kinds', () => {
  assert.equal(messageText({ conversation: 'Привет' }), 'Привет')
  assert.equal(messageText({ extendedTextMessage: { text: 'link http://x' } }), 'link http://x')
  assert.equal(messageText({ ephemeralMessage: { message: { conversation: 'скрытое' } } }), 'скрытое')
  assert.equal(messageText({ imageMessage: { caption: 'планировка' } }), '[фото] планировка')
  assert.equal(messageText({ documentWithCaptionMessage: { message: { documentMessage: { fileName: 'brochure.pdf' } } } }), '[документ] brochure.pdf')
  assert.equal(messageText({ audioMessage: {} }), '[голосовое]')
  assert.equal(messageText({ protocolMessage: { type: 0 } }), null)
  assert.equal(messageText({ reactionMessage: { text: '👍' } }), null)
  assert.equal(messageText(undefined), null)
})

test('only direct chats', () => {
  assert.ok(isDirect('971501234567@s.whatsapp.net'))
  assert.ok(isDirect('12345@lid'))
  assert.ok(!isDirect('1203630@g.us'))
  assert.ok(!isDirect('status@broadcast'))
  assert.ok(!isDirect('123@newsletter'))
})

test('record with pn, lid alt and lid lookup', async () => {
  const base = { message: { conversation: 'hi' }, messageTimestamp: { low: 1764400000, high: 0 }, pushName: 'Oleg' }
  let r = await toRecord({ ...base, key: { id: 'A', remoteJid: '971501234567:3@s.whatsapp.net', fromMe: false } }, 'live')
  assert.deepEqual(r, { t: 'msg', kind: 'live', id: 'A', jid: '971501234567:3@s.whatsapp.net', phone: '971501234567',
    fromMe: false, ts: 1764400000, name: 'Oleg', text: 'hi' })
  r = await toRecord({ ...base, key: { id: 'B', remoteJid: '999@lid', remoteJidAlt: '447900000001@s.whatsapp.net', fromMe: true } }, 'live')
  assert.equal(r.phone, '447900000001'); assert.equal(r.name, '')
  r = await toRecord({ ...base, key: { id: 'C', remoteJid: '888@lid' } }, 'history', async () => '79161234567@s.whatsapp.net')
  assert.equal(r.phone, '79161234567')
  assert.equal(await toRecord({ ...base, key: { id: 'D', remoteJid: '1@g.us' } }, 'live'), null)
  assert.equal(toSeconds(1764400000), 1764400000)
})

test('send limits', async () => {
  const { canSend } = await import('../extract.mjs')
  const cfg = { enabled: true, minGapSec: 25, dailyMax: 2 }
  const rec = { ref: 'cp1', phone: '971501234567', text: 'Hi', approved_at: 1000 }
  assert.equal(canSend({}, rec, 1010, { ...cfg, enabled: false }).ok, false)
  assert.equal(canSend({}, rec, 1010, cfg).ok, true)
  assert.equal(canSend({ sentRefs: ['cp1'] }, rec, 1010, cfg).skip, true)
  assert.ok(canSend({ lastAt: 1000 }, rec, 1010, cfg).wait > 0)
  assert.equal(canSend({}, rec, 1000 + 3600, cfg).ok, false) // одобрение устарело
  const day = new Date(1010 * 1000).toISOString().slice(0, 10)
  assert.equal(canSend({ day, count: 2 }, rec, 1010, cfg).ok, false)
  assert.equal(canSend({}, { ...rec, phone: '12' }, 1010, cfg).ok, false)
})

test('memberGroups: только группы, где номер участник', () => {
  const me = { id: '971500000001:12@s.whatsapp.net', lid: '111222333:12@lid' }
  const all = {
    a: { subject: 'OBG - In by phone', participants: [{ id: '971500000009@s.whatsapp.net' }, { id: '971500000001@s.whatsapp.net' }] },
    b: { subject: 'OBG - In by lid', participants: [{ id: '111222333@lid' }] },
    c: { subject: 'OBG - In by alt', participants: [{ id: '999@lid', phoneNumber: '971500000001@s.whatsapp.net' }] },
    d: { subject: 'OBG - Removed', participants: [{ id: '971500000009@s.whatsapp.net' }] },
    e: { subject: 'OBG - Removed empty', participants: [] }
  }
  const r = _mg(all, me)
  assert.equal(r.total, 5)
  assert.deepEqual(r.subjects, ['OBG - In by phone', 'OBG - In by lid', 'OBG - In by alt'])
})
