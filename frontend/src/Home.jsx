import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react'
import { api, chat } from './api.js'
import Browse, { NO_FILTERS } from './Browse.jsx'
import CartPage, { CartSlip } from './Cart.jsx'
import { FINISHED, STEPS, rupees } from './format.js'
import { Header, Tabs } from './Header.jsx'
import History from './History.jsx'
import Messages from './Messages.jsx'
import { OrderPage, OrdersPage } from './Orders.jsx'
import ProfileFields from './ProfileFields.jsx'
import Question from './Question.jsx'
import Restaurant from './Restaurant.jsx'
import { usePolling } from './usePolling.js'
import { clearCache } from './useResource.js'

function ProfileDialog({ profile, onSaved, onClose }) {
  const dialog = useRef(null)
  const [draft, setDraft] = useState(profile)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => dialog.current.showModal(), [])

  const save = async (event) => {
    event.preventDefault()
    setBusy(true)
    try {
      const { diet, allergens, city, address_line, budget } = draft
      onSaved(await api('/api/profile', 'PUT', { diet, allergens, city, address_line, budget: Number(budget) }))
      dialog.current.close()
    } catch (problem) {
      setError(problem.message)
      setBusy(false)
    }
  }

  return (
    <dialog ref={dialog} onClose={onClose} aria-labelledby="profile-title">
      <form onSubmit={save}>
        <h2 id="profile-title">Your food profile</h2>
        <ProfileFields value={draft} onChange={setDraft} withBudget />
        <div role="alert" className="error">
          {error}
        </div>
        <div className="actions">
          <button className="primary" disabled={busy}>
            {busy ? 'Saving…' : 'Save'}
          </button>
          <button type="button" className="quiet" onClick={() => dialog.current.close()}>
            Cancel
          </button>
        </div>
      </form>
    </dialog>
  )
}

const TITLES = { chat: 'Ask Genie', cart: 'Your cart', orders: 'My orders', history: 'Past chats' }

function decode(text) {
  try {
    return decodeURIComponent(text)
  } catch {
    return text
  }
}
const readRoute = () => {
  const [name, id] = window.location.hash.replace(/^#\/?/, '').split('/')
  if (name === 'search' && id) return { page: 'home', query: decode(id) }
  if (name === 'restaurant' && id) return { page: 'restaurant', id: decode(id) }
  return { page: TITLES[name] ? name : 'home', id }
}
const go = (path) => {
  window.location.hash = `#/${path}`
}

/** Follow the address bar. New pages open at the top; going back returns to where you were. */
function useRoute(onChange) {
  const [route, setRoute] = useState(readRoute)
  const scrolls = useRef(new Map())
  const visit = useRef(0)
  useEffect(() => {
    window.history.scrollRestoration = 'manual'
    const arrive = () => {
      scrolls.current.set(visit.current, window.scrollY)
      const seen = window.history.state?.visit
      visit.current = seen ?? Date.now()
      if (seen === undefined) window.history.replaceState({ visit: visit.current }, '')
      setRoute(readRoute())
      onChange()
    }
    visit.current = window.history.state?.visit ?? 0
    window.history.replaceState({ visit: visit.current }, '')
    window.addEventListener('hashchange', arrive)
    return () => window.removeEventListener('hashchange', arrive)
  }, [onChange])
  useLayoutEffect(() => {
    window.scrollTo(0, scrolls.current.get(visit.current) ?? 0)
  }, [route])
  useEffect(() => {
    const title = route.query ? `“${route.query}”` : TITLES[route.page]
    document.title = title ? `${title} | Twiggy Genie` : 'Twiggy Genie: food delivery that listens'
  }, [route])
  return route
}

export default function Home({ profile, onProfile, onSignOut }) {
  const [notice, setNotice] = useState('')
  const route = useRoute(useCallback(() => setNotice(''), []))
  const [filters, setFilters] = useState(NO_FILTERS)
  const [question, setQuestion] = useState(null)
  const [saving, setSaving] = useState(false)
  const [chatId, setChatId] = useState(null)
  const [messages, setMessages] = useState([])
  const [approval, setApproval] = useState(null)
  const [cart, setCart] = useState(null)
  const [order, setOrder] = useState(null)
  const [loaded, setLoaded] = useState(false)
  const [busy, setBusy] = useState(false)
  const [happy, setHappy] = useState(false)
  const [draft, setDraft] = useState('')
  const [editing, setEditing] = useState(false)
  const input = useRef(null)
  const nextId = useRef(0)

  const loadCart = useCallback(async () => setCart(await api('/api/cart')), [])
  const loadOrder = useCallback(async (id) => setOrder(await api(`/api/orders/${id}`)), [])
  // Looking at an old order must not replace the current one beside the chat.
  const refreshOrder = useCallback((fresh) => {
    setOrder((now) => (now?.id === fresh.id ? fresh : now))
    if (fresh.status === 'CANCELLED') setHappy(false)
  }, [])
  const showChat = useCallback((chat) => {
    setChatId(chat?.id ?? null)
    setApproval(null)
    setMessages(
      (chat?.turns ?? []).flatMap((turn) => [
        { id: nextId.current++, from: 'you', text: turn.user },
        { id: nextId.current++, from: 'genie', text: turn.genie, tools: [] },
      ]),
    )
  }, [])

  useEffect(() => {
    let stale = false
    const load = async () => {
      const [chats, orders] = await Promise.all([api('/api/chats'), api('/api/orders'), loadCart()])
      const latest = chats[0] && (await api(`/api/chats/${chats[0].id}`))
      if (stale) return
      showChat(latest)
      if (orders[0] && !FINISHED.includes(orders[0].status)) setOrder(orders[0])
    }
    load()
      .catch((problem) => !stale && setNotice(problem.message))
      // Nothing can be sent before this, so old messages never replace new ones.
      .finally(() => !stale && setLoaded(true))
    // Finish any payment that went through while this page was closed, without making the page wait for Razorpay.
    api('/api/payments/recover', 'POST')
      .then(async ({ order_ids: [recovered] }) => {
        if (!recovered) return
        go(`orders/${recovered}`)
        await Promise.all([loadCart(), loadOrder(recovered)])
      })
      .catch(() => {}) // It is tried again on the next visit, and before the next payment.
    return () => {
      stale = true
    }
  }, [loadCart, loadOrder, showChat])

  // Keep the order status beside the chat current until the order is finished.
  const orderId = order?.id
  const tracking = order && !FINISHED.includes(order.status)
  const reloadOrder = useCallback(() => loadOrder(orderId).catch(() => {}), [loadOrder, orderId])
  usePolling(reloadOrder, 5000, Boolean(tracking) && ['chat', 'home'].includes(route.page))

  useEffect(() => {
    if (!happy) return
    const timer = setTimeout(() => setHappy(false), 4000)
    return () => clearTimeout(timer)
  }, [happy])

  const say = async (text, fresh = false) => {
    const message = text.trim()
    if (!message || busy || !loaded) return
    const [yours, id] = [nextId.current++, nextId.current++]
    const change = (update) => setMessages((all) => all.map((m) => (m.id === id ? { ...m, ...update(m) } : m)))
    setBusy(true)
    setApproval(null)
    setNotice('')
    setDraft('')
    setMessages((all) => [
      ...all,
      { id: yours, from: 'you', text: message },
      { id, from: 'genie', text: '', tools: [], live: true },
    ])
    let ordered = null
    try {
      await chat(message, fresh ? null : chatId, setChatId, (event) => {
        if (event.type === 'text') change((m) => ({ text: m.text + event.text }))
        else if (event.type === 'text_reset') change(() => ({ text: '' }))
        else if (event.type === 'tool_start')
          change((m) => ({ tools: [...m.tools, { name: event.name, arguments: event.arguments }] }))
        else if (event.type === 'tool_end')
          change((m) => ({
            tools: m.tools.some((tool) => tool.ok === undefined)
              ? m.tools.map((tool) => (tool.ok === undefined ? { ...tool, ok: event.ok, result: event.result } : tool))
              : [...m.tools, { name: event.name, arguments: {}, ok: event.ok, result: event.result }],
          }))
        else if (event.type === 'cart') setCart(event.cart)
        else if (event.type === 'approval') setApproval({ id, ...event })
        else if (event.type === 'order') ordered = event
        else if (event.type === 'error') change(() => ({ text: '', error: event.message }))
      })
    } catch (problem) {
      change(() => ({ error: problem.message }))
    }
    change(() => ({ live: false }))
    setBusy(false)
    input.current?.focus()
    // The saved cart and order are the truth, including after a dropped connection.
    try {
      await Promise.all([loadCart(), ordered && loadOrder(ordered.id)])
      if (ordered && ordered.status !== 'CANCELLED') setHappy(true)
    } catch (problem) {
      setNotice(problem.message)
    }
  }

  const changes = useRef({ latest: 0, queue: Promise.resolve() })
  const setQuantity = (dish, qty) => {
    setApproval(null) // The preview no longer matches the cart.
    setNotice('')
    setSaving(true)
    const change = ++changes.current.latest
    // Show the new number at once, so quick taps count up instead of repeating the same request.
    setCart((now) => {
      const items = now?.items.map((item) =>
        item.dish_id === dish.id ? { ...item, qty, subtotal: item.unit_price * qty } : item,
      )
      return now && { ...now, items, total: items.reduce((sum, item) => sum + item.subtotal, 0) }
    })
    const save = async () => {
      const body = { dish_id: dish.id, qty }
      try {
        let fresh
        try {
          fresh = await api('/api/cart/items', 'POST', body)
        } catch (problem) {
          if (problem.code !== 'CART_RESTAURANT_MISMATCH') throw problem
          const replace = await new Promise((resolve) => {
            setQuestion({
              text: `Your cart has food from another restaurant. Replace it with ${dish.name} from ${dish.restaurant}?`,
              yes: 'Replace cart',
              no: 'Keep my cart',
              onAnswer: resolve,
            })
          })
          setQuestion(null)
          fresh = await (replace
            ? api('/api/cart/items', 'POST', { ...body, replace_cart: true })
            : api('/api/cart'))
        }
        if (change === changes.current.latest) setCart(fresh)
      } catch (problem) {
        setNotice(problem.message)
        await loadCart().catch(() => {})
      } finally {
        if (change === changes.current.latest) setSaving(false)
      }
    }
    // One at a time and in order, so the last tap wins.
    changes.current.queue = changes.current.queue.then(save)
  }

  const ask = (text) => {
    if (busy || !text.trim()) return
    // A new chat, so limits stated in an older one don't quietly apply.
    showChat(null)
    go('chat')
    say(text, true)
  }

  const openChat = async (id) => {
    try {
      showChat(await api(`/api/chats/${id}`))
      go('chat')
    } catch (problem) {
      setNotice(problem.message)
    }
  }

  const newChat = () => {
    showChat(null)
    go('chat')
  }

  const ordered = async (id) => {
    setApproval(null)
    setHappy(true)
    go(`orders/${id}`)
    await Promise.all([loadCart(), loadOrder(id)])
  }

  const signOut = () =>
    onSignOut()
      .then(clearCache)
      .catch((problem) => setNotice(problem.message))

  const quantities = Object.fromEntries(cart?.items.map((item) => [item.dish_id, item.qty]) ?? [])
  const count = cart?.items.reduce((sum, item) => sum + item.qty, 0) ?? 0
  // Menus depend on the food profile, so a changed profile must not show older ones.
  const version = JSON.stringify(profile)
  const browsing = ['home', 'restaurant'].includes(route.page)
  const shared = { profile, version, quantities, busy: busy || !loaded, onAsk: ask, onQuantity: setQuantity }
  return (
    <div className={`shell ${route.page === 'chat' ? 'chatting' : ''}`}>
      <Header
        page={route.page}
        query={route.query ?? ''}
        profile={profile}
        count={count}
        onSearch={(text) => go(text ? `search/${encodeURIComponent(text)}` : '')}
        onEditProfile={() => setEditing(true)}
        onSignOut={signOut}
      />
      {route.page === 'chat' ? (
        <main className="chat-page">
          <div className="chat">
            <div className="chat-head">
              <a className="link" href="#/history">
                Past chats
              </a>
              <button className="link" onClick={newChat} disabled={busy || !messages.length}>
                New chat
              </button>
            </div>
            <Messages
              messages={messages}
              loaded={loaded}
              mood={busy ? 'thinking' : happy ? 'happy' : 'idle'}
              approval={busy ? null : approval}
              onSay={say}
              onChange={() => {
                setApproval(null)
                input.current?.focus()
              }}
            />
            <form
              className="composer"
              onSubmit={(event) => {
                event.preventDefault()
                say(draft)
              }}
            >
              <div className="composer-row">
                <input
                  ref={input}
                  autoFocus
                  aria-label="Message Genie"
                  placeholder="What do you feel like eating?"
                  maxLength={1000}
                  value={draft}
                  onChange={(event) => setDraft(event.target.value)}
                />
                <button className="primary" disabled={busy || !loaded || !draft.trim()}>
                  {busy ? 'Wait…' : 'Send'}
                </button>
              </div>
            </form>
          </div>
          <aside className="slip-side">
            {order && (
              <a className="order-link" href={`#/orders/${order.id}`}>
                <strong>{STEPS[order.status]}</strong>
                <span>Track your order</span>
              </a>
            )}
            <CartSlip cart={cart} busy={busy} onQuantity={setQuantity} />
          </aside>
        </main>
      ) : (
        <main>
          {route.page === 'home' && (
            <Browse
              {...shared}
              query={route.query}
              filters={filters}
              onFilters={setFilters}
              order={tracking ? order : null}
            />
          )}
          {route.page === 'restaurant' && <Restaurant {...shared} key={route.id} id={route.id} />}
          {route.page === 'cart' && (
            <CartPage
              cart={cart}
              address={profile.address_line}
              busy={busy || saving}
              onQuantity={setQuantity}
              onOrdered={ordered}
              onEditProfile={() => setEditing(true)}
            />
          )}
          {route.page === 'orders' &&
            (route.id ? <OrderPage key={route.id} id={route.id} onOrder={refreshOrder} /> : <OrdersPage />)}
          {route.page === 'history' && (
            <History
              current={chatId}
              busy={busy}
              onOpen={openChat}
              onNew={newChat}
              onDeleted={(id) => id === chatId && showChat(null)}
            />
          )}
        </main>
      )}
      {route.page !== 'chat' && (
        <footer>
          <p>
            <strong>Twiggy Genie</strong> is a demo. Orders and deliveries are simulated, and no real food is sent.
          </p>
        </footer>
      )}
      {browsing && count > 0 && (
        <a className="cart-bar" href="#/cart">
          <span>
            {count} {count === 1 ? 'item' : 'items'}, {rupees(cart.total)}
          </span>
          <strong>View cart</strong>
        </a>
      )}
      <Tabs page={route.page} count={count} />
      <div role="alert" className="toast">
        {notice && (
          <>
            <span>{notice}</span>
            <button onClick={() => setNotice('')}>Close</button>
          </>
        )}
      </div>
      {question && <Question {...question} />}
      {editing && (
        <ProfileDialog
          profile={profile}
          onClose={() => setEditing(false)}
          onSaved={(saved) => {
            onProfile(saved)
            setApproval(null)
            loadCart().catch((problem) => setNotice(problem.message))
          }}
        />
      )}
    </div>
  )
}
