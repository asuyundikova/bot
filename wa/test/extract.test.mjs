import { test } from 'node:test'
import assert from 'node:assert/strict'
import { messageText, toRecord, isDirect, toSeconds } from '../extract.mjs'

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
