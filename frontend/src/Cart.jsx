import { useEffect, useState } from 'react'
import { api } from './api.js'
import { confirmCart, payOnline } from './checkout.js'
import Food from './Food.jsx'
import { rupees } from './format.js'
import { allergenName } from './ProfileFields.jsx'
import Quantity from './Quantity.jsx'
import Question from './Question.jsx'

export function CartItems({ cart, busy, onQuantity }) {
  return (
    <ul className="cart-items">
      {cart.items.map((item) => (
        <li key={item.dish_id}>
          <Food name={item.name} />
          <span className="dish">{item.name}</span>
          <span className="price">{rupees(item.subtotal)}</span>
          <Quantity
            dish={{ id: item.dish_id, name: item.name }}
            qty={item.qty}
            disabled={busy}
            onQuantity={onQuantity}
          />
        </li>
      ))}
    </ul>
  )
}

/** The small cart beside the chat. */
export function CartSlip({ cart, busy, onQuantity }) {
  return (
    <section className="slip" aria-label="Your cart">
      <h2>Your cart</h2>
      {cart?.items.length ? (
        <>
          <CartItems cart={cart} busy={busy} onQuantity={onQuantity} />
          <p className="total">
            <span>Total</span> <span>{rupees(cart.total)}</span>
          </p>
          <a className="primary" href="#/cart">
            Go to cart
          </a>
        </>
      ) : (
        <p>Nothing here yet. Dishes you and Genie choose will show up here.</p>
      )}
    </section>
  )
}

export default function CartPage({ cart, address, busy, onQuantity, onOrdered, onEditProfile }) {
  const [online, setOnline] = useState(null)
  const [method, setMethod] = useState(null)
  const [ordering, setOrdering] = useState(false)
  const [error, setError] = useState('')
  const [question, setQuestion] = useState(null)
  const locked = busy || ordering

  useEffect(() => {
    api('/api/payments/config')
      .then(({ enabled }) => {
        setOnline(enabled)
        setMethod(enabled ? 'online' : 'delivery')
      })
      .catch((problem) => setError(problem.message))
  }, [])

  const ask = (text, yes, no) =>
    new Promise((resolve) => {
      setQuestion({
        text,
        yes,
        no,
        onAnswer: (answer) => {
          setQuestion(null)
          resolve(answer)
        },
      })
    })

  const order = async () => {
    setOrdering(true)
    setError('')
    try {
      const confirmation = await confirmCart((total) =>
        ask(`This order is ${rupees(total)}, which is above ₹2,000. Are you sure?`, "Yes, I'm sure", 'Go back'),
      )
      if (!confirmation) return
      const orderId =
        method === 'online'
          ? await payOnline(confirmation)
          : (await api('/api/orders', 'POST', { confirmation_id: confirmation })).id
      if (orderId) await onOrdered(orderId)
      else setError('Payment not completed, so nothing was ordered. Your cart is still here.')
    } catch (problem) {
      setError(problem.message)
    } finally {
      setOrdering(false)
    }
  }

  return (
    <div className="wide cart-page">
      <h1>Your cart</h1>
      <div className={cart?.items.length ? 'cart-columns' : ''}>
        <div>
          {cart?.items.length ? (
            <>
              <CartItems cart={cart} busy={locked} onQuantity={onQuantity} />
              <a className="link" href={`#/restaurant/${cart.restaurant_id}`}>
                Add more from this restaurant
              </a>
            </>
          ) : cart ? (
            <div className="none">
              <p>Your cart is empty.</p>
              <div className="actions">
                <a className="primary" href="#/">
                  Browse restaurants
                </a>
                <a className="quiet" href="#/chat">
                  Ask Genie to choose
                </a>
              </div>
            </div>
          ) : (
            <p>Loading your cart…</p>
          )}
        </div>
        {cart?.items.length > 0 && (
          <section className="slip bill" aria-label="Order summary">
            <h2>Bill</h2>
            <p className="total">
              <span>Total</span> <span>{rupees(cart.total)}</span>
            </p>
            <p>About {cart.eta_minutes} minutes to your door</p>
            <p>
              Deliver to {address || 'no address yet'}.{' '}
              <button className="link" onClick={onEditProfile} disabled={locked}>
                Change
              </button>
            </p>
            {cart.exclude_allergens.length > 0 && (
              <p>Also avoiding {cart.exclude_allergens.map(allergenName).join(', ')}</p>
            )}
            {cart.warnings.map((warning) => (
              <p key={warning} className="warning">
                {warning}
              </p>
            ))}
            <fieldset disabled={locked}>
              <legend>Pay with</legend>
              <label className="pay">
                <input
                  type="radio"
                  name="method"
                  disabled={!online}
                  checked={method === 'online'}
                  onChange={() => setMethod('online')}
                />
                <span>
                  Razorpay
                  <small>
                    {online === false ? "Not set up on this server yet" : 'UPI, card or net banking. Test mode, no real money'}
                  </small>
                </span>
              </label>
              <label className="pay">
                <input
                  type="radio"
                  name="method"
                  checked={method === 'delivery'}
                  onChange={() => setMethod('delivery')}
                />
                <span>Pay on delivery</span>
              </label>
            </fieldset>
            <button className="primary" onClick={order} disabled={locked || !method || !address}>
              {ordering ? 'One moment…' : method === 'online' ? `Order and pay ${rupees(cart.total)}` : 'Place order'}
            </button>
          </section>
        )}
      </div>
      <div role="alert" className="error">
        {error}
      </div>
      {question && <Question {...question} />}
    </div>
  )
}
