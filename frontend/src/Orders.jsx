import { useCallback, useEffect, useRef, useState } from 'react'
import { api } from './api.js'
import { day, FINISHED, rupees, STEPS, time } from './format.js'
import Plate from './Plate.jsx'
import { usePolling } from './usePolling.js'

const PAYMENT = {
  ON_DELIVERY: 'Pay on delivery',
  PAID: 'Paid with Razorpay',
  REFUND_DUE: 'Refund on its way',
  REFUNDED: 'Refunded',
}

/** How far along the line the order is, from 0 to 1, moving smoothly between steps. */
function progress(timeline, now) {
  const times = timeline.map((step) => new Date(step.at).getTime())
  const next = times.findIndex((at) => at > now)
  if (next === -1) return 1
  if (next === 0) return 0
  const within = (now - times[next - 1]) / (times[next] - times[next - 1])
  return (next - 1 + within) / (times.length - 1)
}

export function OrderGraph({ order }) {
  const [now, setNow] = useState(Date.now)
  const live = !FINISHED.includes(order.status)
  useEffect(() => {
    if (!live) return
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [live])

  const done = live ? progress(order.timeline, now) : 1
  const minutes = Math.ceil((new Date(order.timeline.at(-1).at) - now) / 60000)
  const cancelled = order.status === 'CANCELLED'
  return (
    <section
      className={`graph ${cancelled ? 'cancelled' : ''}`}
      style={{ '--steps': order.timeline.length, '--done': done }}
      aria-label="Order progress"
    >
      <h2>
        {STEPS[order.status]}
        {live && <span>{minutes > 1 ? `about ${minutes} minutes left` : 'arriving any moment'}</span>}
      </h2>
      <div className="track">
        <div className="rider">
          <Plate mood={order.status === 'DELIVERED' ? 'happy' : cancelled ? 'shy' : 'idle'} />
        </div>
        <ol>
          {order.timeline.map((step) => (
            <li key={step.status} className={step.reached ? 'reached' : ''}>
              <strong>{STEPS[step.status]}</strong>
              <time dateTime={step.at}>
                {step.reached ? '' : 'around '}
                {time(step.at)}
              </time>
            </li>
          ))}
        </ol>
      </div>
    </section>
  )
}

export function OrderPage({ id, onOrder }) {
  const [order, setOrder] = useState(null)
  const [error, setError] = useState('')
  const [asking, setAsking] = useState(false)
  const [busy, setBusy] = useState(false)
  const live = !order || !FINISHED.includes(order.status)

  const latest = useRef(0)
  const load = useCallback(() => {
    // Only the newest request counts, so a slow answer can't undo a cancellation.
    const request = ++latest.current
    return api(`/api/orders/${id}`).then(
      (fresh) => {
        if (request !== latest.current) return
        setOrder(fresh)
        setError('')
        onOrder(fresh)
      },
      (problem) => request === latest.current && setError(problem.message),
    )
  }, [id, onOrder])
  useEffect(() => {
    load()
  }, [load])
  usePolling(load, 4000, live)

  const cancel = async () => {
    setBusy(true)
    try {
      await api(`/api/orders/${id}/cancel`, 'POST')
      await load()
    } catch (problem) {
      setError(problem.message)
    }
    setAsking(false)
    setBusy(false)
  }

  return (
    <div className="page">
      <a href="#/orders">All orders</a>
      <div role="alert" className="error">
        {error}
      </div>
      {!order && !error && <p>Loading your order…</p>}
      {order && (
        <>
          <h1>{order.restaurant}</h1>
          <OrderGraph order={order} />
          <section className="receipt" aria-label="What you ordered">
            <ul>
              {order.items.map((item, index) => (
                <li key={index}>
                  <span>
                    {item.qty} × {item.name}
                  </span>
                  <span className="price">{rupees(item.price * item.qty)}</span>
                </li>
              ))}
            </ul>
            <p className="total">
              <span>Total</span> <span>{rupees(order.total)}</span>
            </p>
            <p>{PAYMENT[order.payment]}</p>
            <p>Deliver to {order.address}</p>
          </section>
          {['PLACED', 'ACCEPTED'].includes(order.status) &&
            (asking ? (
              <div className="actions">
                <button className="primary" onClick={cancel} disabled={busy}>
                  {busy ? 'Cancelling…' : order.payment === 'PAID' ? 'Yes, cancel and refund me' : 'Yes, cancel it'}
                </button>
                <button className="quiet" onClick={() => setAsking(false)} disabled={busy}>
                  Keep my order
                </button>
              </div>
            ) : (
              <button className="link" onClick={() => setAsking(true)}>
                Cancel this order
              </button>
            ))}
        </>
      )}
    </div>
  )
}

export function OrdersPage() {
  const [orders, setOrders] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => {
    api('/api/orders').then(setOrders, (problem) => setError(problem.message))
  }, [])

  return (
    <div className="page">
      <h1>My orders</h1>
      <div role="alert" className="error">
        {error}
      </div>
      {!orders && !error && <p>Loading your orders…</p>}
      {orders?.length === 0 && (
        <p>
          No orders yet. <a href="#/chat">Ask Genie for something tasty</a>
        </p>
      )}
      <ul className="rows">
        {orders?.map((order) => (
          <li key={order.id}>
            <a href={`#/orders/${order.id}`}>
              <strong>{order.restaurant}</strong>
              <span>{rupees(order.total)}</span>
              <small>{order.items.map((item) => `${item.qty} × ${item.name}`).join(', ')}</small>
              <small className={FINISHED.includes(order.status) ? '' : 'live'}>{STEPS[order.status]}</small>
              <small>{day(order.placed_at)}</small>
            </a>
          </li>
        ))}
      </ul>
    </div>
  )
}
