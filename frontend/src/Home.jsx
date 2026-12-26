import { useCallback, useEffect, useRef, useState } from 'react'
import { api, chat } from './api.js'
import CartPage, { CartSlip } from './Cart.jsx'
import { FINISHED, STEPS } from './format.js'
import History from './History.jsx'
import Messages from './Messages.jsx'
import { OrderPage, OrdersPage } from './Orders.jsx'
import Plate from './Plate.jsx'
import ProfileFields, { DIETS, allergenName } from './ProfileFields.jsx'
import { usePolling } from './usePolling.js'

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

const readRoute = () => {
  const [page = 'chat', id] = window.location.hash.replace(/^#\/?/, '').split('/')
  return { page: ['cart', 'orders', 'history'].includes(page) ? page : 'chat', id }
}
const go = (path) => {
  window.location.hash = `#/${path}`
}

export default function Home({ profile, onProfile, onSignOut }) {
  const [route, setRoute] = useState(readRoute)
  const [chatId, setChatId] = useState(null)
  const [messages, setMessages] = useState([])
  const [approval, setApproval] = useState(null)
  const [cart, setCart] = useState(null)
  const [order, setOrder] = useState(null)
  const [loaded, setLoaded] = useState(false)
  const [busy, setBusy] = useState(false)
  const [happy, setHappy] = useState(false)
  const [notice, setNotice] = useState('')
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
    const change = () => {
      setRoute(readRoute())
      setNotice('')
    }
    window.addEventListener('hashchange', change)
    return () => window.removeEventListener('hashchange', change)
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
  usePolling(reloadOrder, 5000, Boolean(tracking) && route.page === 'chat')

  useEffect(() => {
    if (!happy) return
    const timer = setTimeout(() => setHappy(false), 4000)
    return () => clearTimeout(timer)
  }, [happy])

  const say = async (text) => {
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
      await chat(message, chatId, setChatId, (event) => {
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

  const setQuantity = async (dishId, qty) => {
    setApproval(null) // The preview no longer matches the cart.
    setNotice('')
    try {
      setCart(await api('/api/cart/items', 'POST', { dish_id: dishId, qty }))
    } catch (problem) {
      setNotice(problem.message)
    }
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

  const count = cart?.items.reduce((sum, item) => sum + item.qty, 0) ?? 0
  const tabs = [
    ['chat', 'Chat'],
    ['cart', count ? `Cart (${count})` : 'Cart'],
    ['orders', 'My orders'],
    ['history', 'Past chats'],
  ]
  return (
    <div className={`home ${route.page === 'chat' ? 'with-slip' : ''}`}>
      <aside className="leaf side">
        <p className="brand">Twiggy Genie</p>
        <Plate mood={busy ? 'thinking' : happy ? 'happy' : 'idle'} />
        <nav aria-label="Main">
          {tabs.map(([page, label]) => (
            <a key={page} href={`#/${page}`} aria-current={route.page === page ? 'page' : undefined}>
              {label}
            </a>
          ))}
        </nav>
        <div className="about">
          <p>
            <strong>{DIETS[profile.diet] ?? profile.diet}</strong> in <strong>{profile.city}</strong>
          </p>
          <p>
            {profile.allergens.length ? `Never ${profile.allergens.map(allergenName).join(', ')}` : 'No allergies saved'}
          </p>
        </div>
        <div className="side-actions">
          <button onClick={() => setEditing(true)} disabled={busy}>
            Edit profile
          </button>
          <button onClick={() => onSignOut().catch((problem) => setNotice(problem.message))}>Sign out</button>
        </div>
      </aside>

      {route.page === 'chat' ? (
        <>
          <main className="chat">
            <div className="chat-head">
              <button className="link" onClick={newChat} disabled={busy || !messages.length}>
                New chat
              </button>
            </div>
            <Messages
              messages={messages}
              loaded={loaded}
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
              <div role="alert" className="error">
                {notice}
              </div>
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
          </main>
          <aside className="slip-side">
            {order && (
              <a className="order-link" href={`#/orders/${order.id}`}>
                <strong>{STEPS[order.status]}</strong>
                <span>Track your order</span>
              </a>
            )}
            <CartSlip cart={cart} busy={busy} onQuantity={setQuantity} />
          </aside>
        </>
      ) : (
        <main className="page-side">
          <div role="alert" className="error notice">
            {notice}
          </div>
          {route.page === 'cart' && (
            <CartPage
              cart={cart}
              address={profile.address_line}
              busy={busy}
              onQuantity={setQuantity}
              onAdded={(fresh) => {
                setApproval(null)
                setCart(fresh)
              }}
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
