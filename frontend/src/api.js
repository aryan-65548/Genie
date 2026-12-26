// The access token lives only in memory. A reload gets a new one from the httpOnly refresh cookie.
let token = null
let refreshing = null
let onSignedOut = () => {}

export const setToken = (value) => {
  token = value
}
export const whenSignedOut = (callback) => {
  onSignedOut = callback
}

export class ApiError extends Error {
  constructor(message, status, code) {
    super(message)
    this.status = status
    this.code = code
  }
}

async function toError(response) {
  const { detail } = await response.json().catch(() => ({}))
  if (Array.isArray(detail)) {
    const field = String(detail[0]?.loc?.at(-1) ?? 'form').replace('_', ' ')
    return new ApiError(`Please check the ${field}.`, response.status)
  }
  const message = typeof detail === 'string' ? detail : detail?.message
  const fallback = response.status >= 500 ? "Genie's kitchen isn't responding. Please try again." : 'Something went wrong.'
  return new ApiError(message || fallback, response.status, detail?.code)
}

const TIMEOUT_MS = 60_000

async function send(path, method, body, signal = AbortSignal.timeout(TIMEOUT_MS)) {
  try {
    return await fetch(path, {
      method,
      headers: {
        ...(body && { 'Content-Type': 'application/json' }),
        ...(token && { Authorization: `Bearer ${token}` }),
      },
      body: body && JSON.stringify(body),
      signal,
    })
  } catch {
    throw new ApiError("Can't reach Genie. Check your connection and try again.", 0)
  }
}

export function refresh() {
  refreshing ??= send('/auth/refresh', 'POST')
    .then(async (response) => {
      if (response.ok) token = (await response.json()).token
      else if (response.status !== 401) throw await toError(response)
      return response.ok
    })
    .finally(() => {
      refreshing = null
    })
  return refreshing
}

async function request(path, method = 'GET', body, signal) {
  let response = await send(path, method, body, signal)
  if (response.status === 401 && token) {
    if (await refresh()) response = await send(path, method, body, signal)
    else {
      token = null
      onSignedOut()
      throw new ApiError('You were signed out. Please sign in again.', 401)
    }
  }
  if (!response.ok) throw await toError(response)
  return response
}

export async function api(path, method, body) {
  const response = await request(path, method, body)
  if (response.status === 204) return null
  try {
    return await response.json()
  } catch {
    throw new ApiError('The connection dropped. Please try again.', 0)
  }
}

/** Call onEvent for each server-sent event until the server closes the stream. */
async function readEvents(response, onEvent) {
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = ''
  for (;;) {
    let part
    try {
      part = await reader.read()
    } catch {
      throw new ApiError('The connection dropped before Genie finished.', 0)
    }
    if (part.done) return
    buffer += part.value
    const events = buffer.split('\n\n')
    buffer = events.pop()
    for (const event of events) if (event.startsWith('data: ')) onEvent(JSON.parse(event.slice(6)))
  }
}

// A stream lasts as long as it needs, so it is only stopped by its own signal, never by the time limit.
const noLimit = () => new AbortController().signal

/** The server pushes the order at every new step, and closes the stream when the order is finished. */
export async function watchOrder(id, signal, onOrder) {
  await readEvents(await request(`/api/orders/${id}/events`, 'GET', undefined, signal), onOrder)
}

/** Send a chat message and call onEvent for each server-sent event. Without a chat id it starts a new chat. */
export async function chat(message, chatId, onChat, onEvent) {
  const body = chatId ? { message, conversation_id: chatId } : { message, new_chat: true }
  const response = await request('/api/chat', 'POST', body, noLimit())
  onChat(response.headers.get('X-Conversation-Id'))
  await readEvents(response, onEvent)
}
