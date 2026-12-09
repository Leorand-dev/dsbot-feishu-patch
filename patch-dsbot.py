#!/usr/bin/env python3
"""Idempotent patcher for local ds-bot Feishu adapter behaviour (hash-gated).

UNOFFICIAL. Not affiliated with, endorsed by, or supported by the ds-bot project.
The anchors below quote short fragments of the upstream file so they can be found
and replaced; see NOTICE.md for what that means for licensing.

Reproduces the patched feishu.js byte-for-byte from a known clean install.
Ten edits, all in src/host/im/platforms/feishu.js:

  · feishu-rest-signal / feishu-api-signal — fetch abort signals pass through
    rest()/api(), which the call timeouts below need;
  · feishu-thinking-clock — the note's timing policy at the top of the file:
    20 s refresh tick, tier boundaries at 60 s / 180 s / 300 s, a 15 min switch
    to a 5 min heartbeat, a 2 h give-up, and the 20/40/80 s retry delays;
  · feishu-thinking-helpers — the thinking-note machinery: fifteen random lines,
    1.5 s delay, 3 s call timeout, a self-rescheduling tick that re-renders the
    note with the elapsed time and steps through four tiers, retries a failed
    refresh with a widening delay before it stops and says so, counts the
    events 0.4.8 queues behind a live note, records a posted note in
    env.runtime so a restart can sweep it, and never deletes a card for age;
  · feishu-thinking-on-inbound — direct/mentioned messages arm the note;
  · feishu-queue-depth — counts a chat's waiting events on arrival (the wrap
    keeps inOrder()'s chaining untouched);
  · feishu-card-warn-and-send-patch — upstream already builds schema-2.0
    cards with a column_set of direct button elements (our old v2 fix is
    absorbed); we add a warning when more than five buttons are dropped, a
    plain single-chunk reply PATCHes the note into the answer with an elapsed
    footer, and connect() sweeps notes a restart orphaned;
  · feishu-sendimage-timeout-recall — sendImage() runs under a 10 s timeout
    and recalls the thinking note first: an image-only reply never passes
    through send(), so without this the note would hang until its TTL;
  · feishu-edit-timeout-truncate — edit() runs under a 10 s timeout. Until
    0.4.7 it also truncated an oversized edit with an explicit marker; 0.4.8
    computes the body itself in editedBody(), which always answers a string
    within TEXT_LIMIT, so only the timeout half is still ours (the name is
    kept so the ledger stays comparable);
  · feishu-thinking-clear-on-stop — stop() clears the note timers, drops the
    queue counts and the persisted record, and best-effort deletes notes
    already posted.

What upstream already fixed (as of 0.3.9), so we no longer patch it:
  · im/index.js — the catch-all dropOrigin for non-IM input is gone ("non-IM
    input can join the turn, but cannot claim or withdraw its IM chat"), which
    subsumes our injected-kind exemption; the mixed-mark poisoning path no
    longer exists, so the pre-claim mixed.delete is unneeded too;
  · feishu.js — schema-2.0 cards with direct callback buttons (column_set).
  · 0.3.10 changed only reconnect handling and credential posting (the new
    postAppCredentials); none of it intersects the eight edit sites, so the
    edits carry over from 0.3.9 unchanged.
  · 0.4.0 added inbound media hardening (platforms/media.js: size caps, 20 s
    mediaSignal) and a universal IM fetch timeout — im/index.js:541 wraps the
    adapter's env.fetch with boundedFetch(), 60 s, only when a call sets no
    signal of its own. That 60 s bound does NOT replace these
    edits: the note operations need 3 s and send/edit/sendImage need 10 s, or
    one stalled call holds a chat's send queue for a minute. Because
    boundedFetch steps aside whenever a signal is set, our timed() calls keep
    their tighter budgets. Only the thinking-helpers anchor had to move: 0.4.0
    passes size caps and the stop signal to resource().
  · 0.4.1 and 0.4.2 did not touch feishu.js at all: their file is byte-identical
    to 0.4.0 (29714 bytes, sha256 041bbd44…), so all eight 0.4.0 anchors hit.
    0.4.3 / 0.4.5 / 0.4.6 / 0.4.7 ship that same file.
  · 0.4.8 rewrote feishu.js (39012 bytes, 843 lines, sha256 db1ab396…): per-chat
    inbound ordering (inboundKey + createChatQueue), sum/seq frame reassembly,
    and editedBody() for edits. Six anchors still hit unchanged; three were
    redone — thinking-on-inbound (a `if (stopped) return` now sits before
    onMessage), thinking-clear-on-stop (stop() closes via closeOrTerminate) and
    the edit anchor (editedBody + sentLength). Their 0.4.0-0.4.7 forms live in
    LEGACY_OVERRIDES, so a rollback to one of those installs still patches.

Usage:
  python3 patch-dsbot.py                     apply (idempotent; default root below)
  python3 patch-dsbot.py --root DIR          apply to a copy of the package
  python3 patch-dsbot.py --verify            only report which edits are in place
  python3 patch-dsbot.py --verify --root DIR

Behaviour:
  - Hash gate (not a version gate): the target file's sha256 must be one of
    KNOWN_SOURCE_SHA256, i.e. a clean file whose anchors this script knows.
    A release that leaves feishu.js untouched therefore needs no script edit;
    a release that changes it is refused (exit 2) until a human redoes the
    anchors. A file that already carries every edit passes (idempotence and
    --verify), whatever its hash. The package version is printed for the
    log only and never decides anything.
  - To extend the gate after a real upstream change: (1) diff the new clean
    file against the previous one and redo the EDITS anchors for whatever
    moved; (2) append the new clean file's `sha256sum` to KNOWN_SOURCE_SHA256
    (keep one comment line naming the versions that ship it).
  - Backups go to BACKUP_DIR with a timestamp; a non-default --root gets a
    ".test" suffix so test runs never masquerade as live backups. BACKUP_DIR is
    $DSH_PATCH_BACKUP when set, otherwise ~/.dsh/bot/backup.
  - Writes are tmp-file + os.replace, never in-place rewrites: node_modules
    files are hard-linked to the pnpm store.
  - After applying, every touched file is checked with `node --check`; a
    syntax failure aborts with exit 3 (the patched file is already on disk —
    restore from backup if that happens).
  - Exit codes: 0 ok / 1 anchor or file problem / 2 gate refused (unknown file
    hash) / 3 syntax.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

# Where the ds-bot package lives. Override with $DSH_PATCH_ROOT when the install
# is somewhere else (another profile, a container, a source checkout).
DEFAULT_ROOT = Path(os.environ.get("DSH_PATCH_ROOT") or (Path.home() / ".dsh/profiles/web/node_modules/ds-bot"))
# Where the pre-patch copies go. Override with $DSH_PATCH_BACKUP.
BACKUP_DIR = Path(os.environ.get("DSH_PATCH_BACKUP") or (Path.home() / ".dsh/bot/backup"))
# sha256 of a CLEAN (unpatched) target file whose anchors this script knows.
# Extend it only after redoing the anchors against that file; the versions are
# comments for humans, the hashes are what the gate reads.
# 0.4.0 / 0.4.1 / 0.4.2 / 0.4.3 / 0.4.5 / 0.4.6 / 0.4.7 — 29714 bytes, 663 lines.
# Kept so a rollback to one of those installs still patches; it selects the
# legacy anchors for the three edits 0.4.8 moved.
LEGACY_SOURCE_SHA256 = "041bbd44292a3074c3fc3b3889b693ed70d86109d1847d983b2416dd748819ce"
KNOWN_SOURCE_SHA256 = {
    LEGACY_SOURCE_SHA256,
    # 0.4.8 — 39012 bytes, 843 lines: per-chat inbound ordering, sum/seq frame
    # reassembly, editedBody() for edits. Three anchors were redone for it.
    "db1ab396241390377ea206c4ebe06714a549e0aff2195fdc08fab19cad2f34cd",
}
FILES = {
    "feishu": "src/host/im/platforms/feishu.js",
}

EDITS = [
    ('feishu-thinking-clock', 'feishu',
     r"""const TEXT_LIMIT = 4000
const SOCKET_TIMEOUT = 30_000
""",
     r"""const TEXT_LIMIT = 4000
const SOCKET_TIMEOUT = 30_000
// The thinking note re-renders with the elapsed time, so a waiting user can tell
// thinking from stalled from a long job. Policy knobs live here: a 20 s tick is
// frequent enough to feel live and light enough for the card API.
const THINKING_TICK_MS = 20_000
const THINKING_MID_MS = 60_000
const THINKING_LONG_MS = 180_000
const THINKING_EXIT_MS = 300_000
// Past this the 20 s cadence stops and a slow heartbeat takes over, so a number
// that no longer moves is never left sitting on the card.
const THINKING_STOP_MS = 15 * 60_000
const THINKING_HEARTBEAT_MS = 5 * 60_000
// Two hours is where waiting stops being informative: say so once, then go quiet.
const THINKING_GIVEUP_MS = 2 * 60 * 60_000
// A failed refresh is retried at these delays before the clock gives up. One
// rate-limit blip must not freeze the card for the rest of the turn.
const THINKING_RETRY_DELAYS_MS = [20_000, 40_000, 80_000]
"""),
    ('feishu-rest-signal', 'feishu',
     r"""      return token
    }

    const rest = async (path, { method = 'POST', body } = {}) =>
      api(env, apiBase(env, fields), await freshToken(), path, { method, body })

    const sendFrame = (buffer) => { if (socket?.readyState === 1) socket.send(buffer) }
""",
     r"""      return token
    }

    const rest = async (path, { method = 'POST', body, signal } = {}) =>
      api(env, apiBase(env, fields), await freshToken(), path, { method, body, signal })

    const sendFrame = (buffer) => { if (socket?.readyState === 1) socket.send(buffer) }
"""),
    ('feishu-thinking-helpers', 'feishu',
     r"""      payload: Buffer.from(JSON.stringify({ code: 200, headers: {}, data: '' })),
      payloadType: 'json',
    }))

    const downloadResource = (messageId, key, resourceType) => freshToken()
""",
     r"""      payload: Buffer.from(JSON.stringify({ code: 200, headers: {}, data: '' })),
      payloadType: 'json',
    }))

    // Feishu has no typing indicator. A card carries the note while the turn is busy,
    // and the same card becomes the answer when the reply arrives: text cannot be
    // PATCHed into a card, but one card can be PATCHed into another. Fallbacks
    // (buttons, split text, a failed edit) recall the note and send afresh.
    const thinking = new Map()
    const THINKING_DELAY_MS = 1500
    // The note answers "thinking, stuck, or a long job?" on its own: it carries the
    // elapsed time and re-renders on a tick, stepping through four tiers whose
    // boundaries are the THINKING_* constants at the top of this file.
    const CALL_TIMEOUT_MS = 3_000
    // The calls that deliver real traffic get a wider budget: a slow Feishu API
    // must not silently swallow a reply. A timeout here rejects, so the send
    // queue's own retry/failure path takes over.
    const SEND_TIMEOUT_MS = 10_000
    // A fixed line reads like a canned bot; a small set of short replies does not.
    const THINKING_NOTES = [
      '🤔 收到，正在思考…',
      '🧠 稍等，我理一下',
      '⏳ 正在处理，马上好',
      '👀 我看看',
      '🔍 查一下再回你',
      '💭 想一下',
      '🔎 让我找找',
      '📚 翻一下资料',
      '🧩 正在理线索',
      '⚙️ 先跑一遍看看',
      '✍️ 正在整理答案',
      '🧭 先把思路捋顺',
      '🐢 稍等，慢一点但稳',
      '🛠️ 动手试试',
      '🎯 对准问题看看',
    ]
    // What the card says once the clock stops telling the truth. Never a tool name,
    // an argument, a path or a search result — the card is visible to the whole chat.
    const PAUSED_TEXT = '⏳ 更新时间暂停，任务仍在进行'
    const HEARTBEAT_TEXT = '⏳ 仍在运行（已超过 15 分钟）'
    const GIVEUP_TEXT = '⚠️ 这轮好像卡住了，可以发消息让我重来'
    const RESTART_TEXT = '⏳ 这轮被重启打断了，可以再发一次'
    const thinkingNote = () => THINKING_NOTES[Math.floor(Math.random() * THINKING_NOTES.length)]
    const thinkingSeconds = held => Math.floor((Date.now() - held.startedAt) / 1000)
    // 0.4.8 serializes a chat's events through inOrder(): one that arrives while a
    // note is live waits behind the running turn, so the card says how many.
    const queued = new Map()
    const queueSuffix = (chatKey) => {
      const depth = queued.get(chatKey) ?? 0
      return depth > 0 ? ` · 队列 ${depth} 条` : ''
    }
    // Counting must not reorder anything: inOrder() still chains the calls. The
    // depth rises when the event arrives — the wait is what the user sees — and
    // falls when that event's own handler settles.
    const noteQueued = (chatKey, run) => {
      const counted = chatKey !== '' && thinking.has(chatKey)
      if (counted) queued.set(chatKey, (queued.get(chatKey) ?? 0) + 1)
      return () => {
        let promise
        try { promise = Promise.resolve(run()) } catch (error) { promise = Promise.reject(error) }
        return promise.finally(() => {
          if (!counted) return
          const left = (queued.get(chatKey) ?? 1) - 1
          if (left > 0) queued.set(chatKey, left)
          else queued.delete(chatKey)
        })
      }
    }
    // One line per tier: what is happening and for how long. Never a tool name,
    // argument, path or search result — the card is visible to the whole chat.
    const thinkingText = (held) => {
      const seconds = thinkingSeconds(held)
      const queue = queueSuffix(held.chatKey)
      if (seconds < THINKING_MID_MS / 1000) return `${held.note} · 已 ${seconds} 秒${queue}`
      const minutes = Math.floor(seconds / 60)
      const rest = seconds % 60
      if (seconds < THINKING_LONG_MS / 1000) return `⏳ 还在处理 · 已 ${minutes} 分 ${rest} 秒${queue}`
      if (seconds < THINKING_EXIT_MS / 1000) return `🛠️ 这轮有点长，还在跑 · 已 ${minutes} 分 ${rest} 秒${queue}`
      return `⏳ 已 ${minutes} 分钟，你可以直接发消息打断我${queue}`
    }
    const elapsedLabel = (held) => {
      const seconds = Math.max(0, thinkingSeconds(held))
      return seconds < 60 ? `${seconds} 秒` : `${Math.floor(seconds / 60)} 分 ${seconds % 60} 秒`
    }
    // The answer rides the note's own card, so the footer has to fit inside the
    // same limit; when it does not, the answer wins and the footer is dropped
    // with a log line rather than pushing the tail of the reply out of the card.
    const withFooter = (body, footer) => {
      if (Array.from(body).length + Array.from(footer).length <= TEXT_LIMIT) return `${body}${footer}`
      env.log?.warn?.('ds-bot im: feishu answer card left no room for its elapsed footer')
      return body
    }
    // Recall and edit calls must never hold a chat's send queue: give up after three
    // seconds and let the caller ignore the failure.
    const timed = async (path, options = {}, timeoutMs = CALL_TIMEOUT_MS) => {
      const controller = new AbortController()
      const timer = setTimeout(() => controller.abort(), timeoutMs)
      timer.unref?.()
      try {
        return await rest(path, { ...options, signal: controller.signal })
      } finally {
        clearTimeout(timer)
      }
    }
    // Zombie notes: a restart empties `thinking`, and a card already posted would
    // then sit on Feishu for ever. env.runtime is the connection's own persisted
    // store — the host writes it as a temp file and renames it — so the record
    // survives a restart without a path of our own. Every read and write is
    // guarded: a read-only or missing runtime must never break the adapter.
    const NOTES_KEY = 'feishuThinking'
    const readNotes = () => {
      try {
        const stored = env.runtime?.get?.()?.[NOTES_KEY]
        return Array.isArray(stored)
          ? stored.filter(entry => typeof entry?.chatKey === 'string' && typeof entry?.messageId === 'string')
          : []
      } catch { return [] }
    }
    const writeNotes = (list) => {
      try { env.runtime?.set?.({ [NOTES_KEY]: list }) } catch { /* runtime unavailable */ }
    }
    const rememberNote = (chatKey, messageId, startedAt) => {
      writeNotes([...readNotes().filter(entry => entry.chatKey !== chatKey), { chatKey, messageId, startedAt }])
    }
    const forgetNote = (chatKey) => {
      const list = readNotes()
      const kept = list.filter(entry => entry.chatKey !== chatKey)
      if (kept.length !== list.length) writeNotes(kept)
    }
    // Forget the note for a chat, but only when this is still the one on record: a
    // late send of an older note deletes its own message instead.
    const forgetThinking = (chatKey, held) => {
      if (thinking.get(chatKey) !== held) return false
      thinking.delete(chatKey)
      clearTimeout(held.timer)
      clearTimeout(held.tick)
      return true
    }
    const deleteMessage = messageId =>
      timed(`/open-apis/im/v1/messages/${messageId}`, { method: 'DELETE' }).catch(() => {})
    const recallThinking = async (chatKey) => {
      const held = thinking.get(chatKey)
      if (held === undefined) return
      forgetThinking(chatKey, held)
      if (held.messageId !== undefined) await deleteMessage(held.messageId)
      forgetNote(chatKey)
    }
    const patchNote = (held, text) => timed(`/open-apis/im/v1/messages/${held.messageId}`, {
      method: 'PATCH',
      body: { msg_type: 'interactive', content: card(text) },
    })
    // The clock is a self-rescheduling timeout rather than an interval: a failed
    // refresh has to be able to widen its own next delay.
    const armTick = (held, delayMs) => {
      // stop() may have run while a refresh was in flight; never re-arm after it.
      if (thinking.get(held.chatKey) !== held) return
      held.tick = setTimeout(() => { void runTick(held) }, delayMs)
      held.tick.unref?.()
    }
    // One failed refresh is retried with a widening delay; only when every retry is
    // used up does the clock stop, and then the card says why. Age alone still
    // never deletes a note: a card that vanishes mid-turn reads as a crash.
    const retryOrStop = (held) => {
      const delay = THINKING_RETRY_DELAYS_MS[held.retries]
      if (delay === undefined) {
        held.shown = PAUSED_TEXT
        void patchNote(held, PAUSED_TEXT).catch(() => {})
        return false
      }
      held.retries += 1
      armTick(held, delay)
      return true
    }
    const runTick = async (held) => {
      held.tick = undefined
      if (thinking.get(held.chatKey) !== held || held.messageId === undefined) return
      const age = Date.now() - held.startedAt
      if (age >= THINKING_GIVEUP_MS) {
        // The turn is not coming back on its own: say so once, then stay quiet.
        if (held.shown !== GIVEUP_TEXT) {
          held.shown = GIVEUP_TEXT
          void patchNote(held, GIVEUP_TEXT).catch(() => {})
        }
        return
      }
      if (age >= THINKING_STOP_MS) {
        // A low-frequency heartbeat with no number in it: a count that stopped
        // moving reads as a frozen card, so this wording carries no seconds.
        try {
          await patchNote(held, HEARTBEAT_TEXT)
          held.shown = HEARTBEAT_TEXT
          held.retries = 0
        } catch {
          retryOrStop(held)
          return
        }
        armTick(held, THINKING_HEARTBEAT_MS)
        return
      }
      const text = thinkingText(held)
      if (text !== held.shown) {
        try {
          await patchNote(held, text)
          held.shown = text
          held.retries = 0
        } catch {
          // The wording never reached the card, so `shown` stays behind and the
          // retry sends it again.
          retryOrStop(held)
          return
        }
      }
      armTick(held, THINKING_TICK_MS)
    }
    const showThinking = (chatKey) => {
      if (chatKey === '' || thinking.has(chatKey)) return
      const held = {
        chatKey,
        timer: undefined,
        tick: undefined,
        messageId: undefined,
        startedAt: Date.now(),
        note: thinkingNote(),
        shown: undefined,
        retries: 0,
      }
      thinking.set(chatKey, held)
      held.timer = setTimeout(() => {
        held.timer = undefined
        void timed('/open-apis/im/v1/messages?receive_id_type=chat_id', {
          body: { receive_id: chatKey, msg_type: 'interactive', content: card(held.note) },
        }).then((sent) => {
          const id = String(sent?.data?.message_id ?? '')
          if (id === '') return
          if (thinking.get(chatKey) !== held) {
            void deleteMessage(id)
            return
          }
          held.messageId = id
          held.shown = held.note
          rememberNote(chatKey, id, held.startedAt)
          armTick(held, THINKING_TICK_MS)
        }).catch(() => {})
      }, THINKING_DELAY_MS)
      held.timer.unref?.()
    }
    // A restart emptied the map, so anything this adapter posted before it is still
    // on Feishu with nobody left to settle it: say what happened, then drop the
    // record. Best effort — nothing here may delay or break connect().
    const cleanupZombies = () => {
      try {
        const list = readNotes()
        if (list.length === 0) return
        writeNotes([])
        for (const entry of list) {
          void timed(`/open-apis/im/v1/messages/${entry.messageId}`, {
            method: 'PATCH',
            body: { msg_type: 'interactive', content: card(RESTART_TEXT) },
          }).catch(() => {})
        }
      } catch { /* never block connect() */ }
    }

    const downloadResource = (messageId, key, resourceType) => freshToken()
"""),
    ('feishu-thinking-on-inbound', 'feishu',
     r"""        const sender = event.sender?.sender_id?.open_id ?? event.sender?.user_id ?? ''
        if (stopped) return
        await handlers.onMessage({
""",
     r"""        const sender = event.sender?.sender_id?.open_id ?? event.sender?.user_id ?? ''
        if (stopped) return
        if (direct || mentioned) showThinking(String(message.chat_id ?? ''))
        await handlers.onMessage({
"""),
    ('feishu-queue-depth', 'feishu',
     r"""        const task = () => dispatch(type, payload)
        void (key === '' ? task() : inOrder(key, task))
""",
     r"""        const task = () => dispatch(type, payload)
        void (key === '' ? task() : inOrder(key, noteQueued(key, task)))
"""),
    ('feishu-card-warn-and-send-patch', 'feishu',
     r"""      if (!stopped) await open()
    })()

    const card = (text, buttons) => JSON.stringify({
      schema: '2.0',
      body: {
        elements: [
          { tag: 'markdown', content: text },
          ...(buttons?.length > 0 ? [{
            // Schema 2.0 removed the `action` container; buttons live in column_set with callback behaviors.
            tag: 'column_set',
            flex_mode: 'flow',
            horizontal_spacing: '8px',
            columns: buttons.slice(0, 5).map(button => ({
              tag: 'column',
              width: 'auto',
              elements: [{
                tag: 'button',
                type: 'primary',
                text: { tag: 'plain_text', content: button.label.slice(0, 20) },
                behaviors: [{ type: 'callback', value: { v: button.data } }],
              }],
            })),
          }] : []),
        ],
      },
    })

    return {
      send: async (chat, { text, buttons }) => {
        const chunks = chunkMarkdown(String(text ?? ''), TEXT_LIMIT)
        let messageId
        for (const [index, chunk] of chunks.entries()) {
          const interactive = buttons !== undefined && index === chunks.length - 1
          const sent = await rest('/open-apis/im/v1/messages?receive_id_type=chat_id', {
            body: {
              receive_id: chat.key,
              msg_type: interactive ? 'interactive' : 'text',
              content: interactive ? card(chunk, buttons) : JSON.stringify({ text: chunk }),
            },
          })
          messageId = String(sent?.data?.message_id ?? messageId ?? '')
        }
        return { messageId }
""",
     r"""      if (!stopped) await open()
    })()

    const card = (text, buttons) => {
      if (buttons !== undefined && buttons.length > 5) {
        // Feishu caps a card at five buttons; dropping the rest silently would
        // hide options the user was offered, so at least leave a trace.
        env.log?.warn?.('ds-bot im: feishu card shows 5 of %d buttons', buttons.length)
      }
      return JSON.stringify({
        schema: '2.0',
        body: {
          elements: [
            { tag: 'markdown', content: text },
            ...(buttons?.length > 0 ? [{
              // Schema 2.0 removed the `action` container; buttons live in column_set with callback behaviors.
              tag: 'column_set',
              flex_mode: 'flow',
              horizontal_spacing: '8px',
              columns: buttons.slice(0, 5).map(button => ({
                tag: 'column',
                width: 'auto',
                elements: [{
                  tag: 'button',
                  type: 'primary',
                  text: { tag: 'plain_text', content: button.label.slice(0, 20) },
                  behaviors: [{ type: 'callback', value: { v: button.data } }],
                }],
              })),
            }] : []),
          ],
        },
      })
    }

    // A restart emptied the in-memory map: any card this adapter posted before it
    // is still on Feishu with nobody left to settle it. Best effort, never blocks.
    void cleanupZombies()

    return {
      send: async (chat, { text, buttons }) => {
        const chunks = chunkMarkdown(String(text ?? ''), TEXT_LIMIT)
        const held = thinking.get(chat.key)
        if (held !== undefined) {
          const placeholder = held.messageId
          const plain = buttons === undefined || buttons.length === 0
          if (plain && chunks.length === 1 && placeholder !== undefined) {
            // The note becomes the answer: same card, no second message, and the
            // card says how long the turn took. Only this branch carries the
            // footer; a recalled note never becomes the answer.
            const body = withFooter(chunks[0], `\n\n· 用时 ${elapsedLabel(held)}`)
            forgetThinking(chat.key, held)
            try {
              await timed(`/open-apis/im/v1/messages/${placeholder}`, {
                method: 'PATCH',
                body: { msg_type: 'interactive', content: card(body) },
              })
              forgetNote(chat.key)
              return { messageId: placeholder }
            } catch {
              // The card did not take the answer: clear it and send a fresh message.
              await deleteMessage(placeholder)
              forgetNote(chat.key)
            }
          } else {
            await recallThinking(chat.key)
          }
        }
        let messageId
        for (const [index, chunk] of chunks.entries()) {
          const interactive = buttons !== undefined && index === chunks.length - 1
          const sent = await timed('/open-apis/im/v1/messages?receive_id_type=chat_id', {
            body: {
              receive_id: chat.key,
              msg_type: interactive ? 'interactive' : 'text',
              content: interactive ? card(chunk, buttons) : JSON.stringify({ text: chunk }),
            },
          }, SEND_TIMEOUT_MS)
          messageId = String(sent?.data?.message_id ?? messageId ?? '')
        }
        return { messageId }
"""),
    ('feishu-sendimage-timeout-recall', 'feishu',
     r"""        const sent = await rest('/open-apis/im/v1/messages?receive_id_type=chat_id', {
          body: {
            receive_id: chat.key,
            msg_type: 'image',
            content: JSON.stringify({ image_key: imageKey }),
          },
        })
        return { messageId: String(sent?.data?.message_id ?? '') }
""",
     r"""        // An image-only reply never goes through send(), so nothing else would
        // recall the note: drop it now that the real answer is one call away.
        await recallThinking(chat.key)
        const sent = await timed('/open-apis/im/v1/messages?receive_id_type=chat_id', {
          body: {
            receive_id: chat.key,
            msg_type: 'image',
            content: JSON.stringify({ image_key: imageKey }),
          },
        }, SEND_TIMEOUT_MS)
        return { messageId: String(sent?.data?.message_id ?? '') }
"""),
    ('feishu-edit-timeout-truncate', 'feishu',
     r"""        const last = editedBody(text, sentLength)
        await rest(`/open-apis/im/v1/messages/${messageId}`, {
          method: 'PATCH',
          body: { msg_type: 'interactive', content: card(toMarkdown(last), buttons) },
        })
""",
     r"""        const last = editedBody(text, sentLength)
        // 0.4.8 owns the body: editedBody() always answers a string within
        // TEXT_LIMIT, so the truncate-with-a-marker half of this edit is retired.
        // What is still ours is the budget: a stalled PATCH must not hold a
        // chat's send queue for the 60 s the ambient fetch allows.
        await timed(`/open-apis/im/v1/messages/${messageId}`, {
          method: 'PATCH',
          body: { msg_type: 'interactive', content: card(toMarkdown(last), buttons) },
        }, SEND_TIMEOUT_MS)
"""),
    ('feishu-thinking-clear-on-stop', 'feishu',
     r"""        clearTimeout(reconnectTimer)
        clearSocketTimers()
        parts.clear()
        const previous = socket
        socket = undefined
        closeOrTerminate(previous, 1000, 'stop')
""",
     r"""        clearTimeout(reconnectTimer)
        clearSocketTimers()
        parts.clear()
        for (const held of thinking.values()) {
          clearTimeout(held.timer)
          clearTimeout(held.tick)
          // A note already posted must not survive the adapter: nobody holds its
          // message id once this map is gone, so try to delete it now.
          if (held.messageId !== undefined) void deleteMessage(held.messageId)
        }
        thinking.clear()
        queued.clear()
        // The cards this stop() deletes must not come back as zombies on the next
        // start, so the persisted record goes with them.
        writeNotes([])
        const previous = socket
        socket = undefined
        closeOrTerminate(previous, 1000, 'stop')
"""),
    ('feishu-api-signal', 'feishu',
     r"""async function api(env, base, token, path, { method = 'GET', body } = {}) {
  const response = await env.fetch(`${base}${path}`, {
    method,
    headers: { authorization: `Bearer ${token}`, 'content-type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
""",
     r"""async function api(env, base, token, path, { method = 'GET', body, signal } = {}) {
  const response = await env.fetch(`${base}${path}`, {
    method,
    headers: { authorization: `Bearer ${token}`, 'content-type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal,
  })
"""),
]

LEGACY_OVERRIDES = {
    'feishu-thinking-on-inbound': (
        "          else env.log?.warn?.('ds-bot im: feishu %s download failed for %s', String(message.message_type), String(message.message_id ?? ''))\n        }\n        const sender = event.sender?.sender_id?.open_id ?? event.sender?.user_id ?? ''\n        await handlers.onMessage({\n          chat: { key: String(message.chat_id ?? ''), kind: direct ? 'direct' : 'group', title: String(message.chat_id ?? '') },\n          sender: { id: String(sender), name: String(sender) },\n",
        "          else env.log?.warn?.('ds-bot im: feishu %s download failed for %s', String(message.message_type), String(message.message_id ?? ''))\n        }\n        const sender = event.sender?.sender_id?.open_id ?? event.sender?.user_id ?? ''\n        if (direct || mentioned) showThinking(String(message.chat_id ?? ''))\n        await handlers.onMessage({\n          chat: { key: String(message.chat_id ?? ''), kind: direct ? 'direct' : 'group', title: String(message.chat_id ?? '') },\n          sender: { id: String(sender), name: String(sender) },\n",
    ),
    'feishu-edit-timeout-truncate': (
        "      edit: async (chat, messageId, { text, buttons }) => {\n        await rest(`/open-apis/im/v1/messages/${messageId}`, {\n          method: 'PATCH',\n          body: { msg_type: 'interactive', content: card(toMarkdown(text).slice(0, TEXT_LIMIT), buttons) },\n        })\n      },",
        "      edit: async (chat, messageId, { text, buttons }) => {\n        // A settled card is edited in place; the message-id bookkeeping above\n        // tracks this exact message, so deleting and resending would break the\n        // card ledger. When the text cannot fit one card, cut it but say so and\n        // leave a log line — never lose the tail silently.\n        const full = toMarkdown(text)\n        const points = Array.from(full).length\n        const body = points > TEXT_LIMIT\n          ? `${Array.from(full).slice(0, TEXT_LIMIT - 30).join('')}\\n\\n…（已截断，内容超长）`\n          : full\n        if (points > TEXT_LIMIT) {\n          env.log?.warn?.('ds-bot im: feishu card edit truncated from %d chars', points)\n        }\n        await timed(`/open-apis/im/v1/messages/${messageId}`, {\n          method: 'PATCH',\n          body: { msg_type: 'interactive', content: card(body, buttons) },\n        }, SEND_TIMEOUT_MS)\n      },",
    ),
    'feishu-thinking-clear-on-stop': (
        "        clearTimeout(reconnectTimer)\n        clearSocketTimers()\n        parts.clear()\n        const previous = socket\n        socket = undefined\n        try { previous?.close(1000, 'stop') } catch { /* not open */ }\n",
        "        clearTimeout(reconnectTimer)\n        clearSocketTimers()\n        parts.clear()\n        for (const held of thinking.values()) {\n          clearTimeout(held.timer)\n          clearTimeout(held.tick)\n          // A note already posted must not survive the adapter: nobody holds its\n          // message id once this map is gone, so try to delete it now.\n          if (held.messageId !== undefined) void deleteMessage(held.messageId)\n        }\n        thinking.clear()\n        queued.clear()\n        // The cards this stop() deletes must not come back as zombies on the next\n        // start, so the persisted record goes with them.\n        writeNotes([])\n        const previous = socket\n        socket = undefined\n        try { previous?.close(1000, 'stop') } catch { /* not open */ }\n",
    ),
}
# Anchors that only exist in the 0.4.8 file: a rollback install has no inOrder().
LEGACY_SKIP = {'feishu-queue-depth'}


def edits_for(legacy: bool):
    """The nine edits, with the three anchors that 0.4.8 moved swapped back.

    Only those three differ between the two clean files; the other six anchors
    are byte-identical in 0.4.0-0.4.7 and 0.4.8, so one table serves both.
    """
    if not legacy:
        return EDITS
    return [(name, key, *LEGACY_OVERRIDES.get(name, (old, new)))
            for name, key, old, new in EDITS if name not in LEGACY_SKIP]


def fail(code: int, message: str) -> int:
    print(f"FAIL {message}", file=sys.stderr)
    return code


def read_version(root: Path) -> str:
    package = root / "package.json"
    if not package.is_file():
        raise SystemExit(fail(1, f"missing {package}"))
    return str(json.loads(package.read_text(encoding="utf-8")).get("version", ""))


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def replace_atomically(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + f".patch-tmp-{os.getpid()}")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


def node_check(path: Path) -> bool:
    node = shutil.which("node")
    if node is None:
        print("WARN node not found on PATH; skipping syntax check", file=sys.stderr)
        return True
    result = subprocess.run([node, "--check", str(path)], capture_output=True, text=True)
    if result.returncode != 0:
        print(f"FAIL node --check {path}\n{result.stderr}", file=sys.stderr)
        return False
    return True


def main() -> int:
    parser = argparse.ArgumentParser(description="Apply or verify the local ds-bot Feishu patches (hash-gated).")
    parser.add_argument("--root", default=str(DEFAULT_ROOT), help="ds-bot package directory (default: the live install)")
    parser.add_argument("--verify", action="store_true", help="only check which edits are in place; change nothing")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    if not root.is_dir():
        return fail(1, f"root is not a directory: {root}")
    version = read_version(root)
    path = root / FILES["feishu"]
    if not path.is_file():
        return fail(1, f"missing {path}")
    text = path.read_text(encoding="utf-8")
    digest = sha256_of(path)
    # A file already carrying every edit is the patched state: idempotence and
    # --verify must work on it whatever its hash. Two anchor sets exist, so both
    # patched shapes are recognised (current first, then the 0.4.0-0.4.7 one).
    edits = None
    for legacy in (False, True):
        if all(new in text for _name, _key, _old, new in edits_for(legacy)):
            edits = edits_for(legacy)
            print(f"gate: ds-bot {version} (log only); {path.name} already patched "
                  f"({'0.4.0-0.4.7' if legacy else '0.4.8+'} anchors), sha256 {digest[:12]}…")
            break
    if edits is None and digest in KNOWN_SOURCE_SHA256:
        edits = edits_for(digest == LEGACY_SOURCE_SHA256)
        print(f"gate: ds-bot {version} (log only); {path.name} is a known clean original "
              f"({'0.4.0-0.4.7' if digest == LEGACY_SOURCE_SHA256 else '0.4.8+'} anchors), sha256 {digest[:12]}…")
    if edits is None:
        print(f"FAIL {path.name} sha256 {digest} is not a known clean original.", file=sys.stderr)
        for known in sorted(KNOWN_SOURCE_SHA256):
            print(f"     known: {known}", file=sys.stderr)
        print(f"     ds-bot version {version!r} is logged only; the gate reads the file hash.", file=sys.stderr)
        print("     The file changed upstream. Diff it against the previous clean file, redo the", file=sys.stderr)
        print("     EDITS anchors, then add the new sha256 to KNOWN_SOURCE_SHA256 in this script.", file=sys.stderr)
        return 2

    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    is_live = root == DEFAULT_ROOT.resolve()
    backed_up: set[Path] = set()
    touched: list[Path] = []
    status = {"OK": 0, "already": 0, "patched": 0, "MISSING": 0, "DRIFT": 0, "FAIL": 0}

    for name, key, old, new in edits:
        path = root / FILES[key]
        if not path.is_file():
            status["FAIL"] += 1
            print(f"FAIL {name}: missing {path}")
            continue
        text = path.read_text(encoding="utf-8")
        if new in text:
            status["OK" if args.verify else "already"] += 1
            print(f"OK   {name}: {'in place' if args.verify else 'already patched'}")
        elif old in text:
            if args.verify:
                status["MISSING"] += 1
                print(f"MISS {name}: original text found, patch not applied")
                continue
            if text.count(old) != 1:
                status["FAIL"] += 1
                print(f"FAIL {name}: anchor matches {text.count(old)} times in {path.name}")
                continue
            if path not in backed_up:
                BACKUP_DIR.mkdir(parents=True, exist_ok=True)
                suffix = f"{stamp}.bak" if is_live else f"{stamp}.test.bak"
                shutil.copy2(path, BACKUP_DIR / f"{path.name}.{suffix}")
                backed_up.add(path)
            replace_atomically(path, text.replace(old, new, 1))
            status["patched"] += 1
            if path not in touched:
                touched.append(path)
            print(f"OK   {name}: patched")
        else:
            status["DRIFT" if args.verify else "FAIL"] += 1
            print(f"{'DRIFT' if args.verify else 'FAIL '} {name}: anchor not found in {path.name} — upstream changed?")

    if touched:
        print(f"changed {len(touched)} file(s); syntax check…")
        for path in touched:
            if not node_check(path):
                print(f"     Restore the last backup from {BACKUP_DIR} before retrying.", file=sys.stderr)
                return 3
        where = "backups in " + str(BACKUP_DIR) + ("" if is_live else " (*.test.bak from a test root)")
        print(f"done: {status['patched']} patched, {status['already']} already, {where}")
    elif args.verify:
        print(f"verify done: {status['OK']} in place, {status['MISSING']} missing, {status['DRIFT']} edit drift")
    else:
        print("done: nothing to change")

    if args.verify:
        return 0 if not (status["MISSING"] or status["DRIFT"] or status["FAIL"]) else 1
    return 0 if (status["FAIL"] or status["DRIFT"]) == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
