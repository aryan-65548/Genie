import { useEffect, useRef, useState } from 'react'
import { api } from './api.js'
import { confirmCart, payOnline } from './checkout.js'
import { rupees } from './format.js'
import { allergenName } from './ProfileFields.jsx'

export function CartItems({ cart, busy, onQuantity }) {
  return (
    <ul className="cart-items">
      {cart.items.map((item) => (
        <li key={item.dish_id}>
          <span className="dish">{item.name}</span>
          <span className="price">{rupees(item.subtotal)}</span>
          <span className="quantity">
            <button
              aria-label={`One less ${item.name}`}
              disabled={busy}
              onClick={() => onQuantity(item.dish_id, item.qty - 1)}
            >
              −
            </button>
            {item.qty}
            <button
              aria-label={`One more ${item.name}`}
              disabled={busy || item.qty >= 50}
              onClick={() => onQuantity(item.dish_id, item.qty + 1)}
            >
              +
            </button>
          </span>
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

function AddFood({ cart, busy, onAdd }) {
  const [query, setQuery] = useState('')
  const [found, setFound] = useState(null)
  const [error, setError] = useState('')
  const [searching, setSearching] = useState(false)

  const search = async (event) => {
    event.preventDefault()
    setSearching(true)
    setError('')
    try {
      const rows = await api(`/api/restaurants?q=${encodeURIComponent(query.trim())}`)
      const open = rows.filter((row) => row.is_open)
      // The cart's own restaurant comes first, since adding from another one replaces the cart.
      open.sort((a, b) => (b.id === cart?.restaurant_id) - (a.id === cart?.restaurant_id))
      setFound(open.slice(0, 6))
    } catch (problem) {
      setError(problem.message)
    } finally {
      setSearching(false)
    }
  }

  return (
    <section className="add-food" aria-labelledby="add-title">
      <h2 id="add-title">Add something yourself</h2>
      <form className="composer-row" onSubmit={search}>
        <input
          aria-label="Search for a dish or restaurant"
          placeholder="Dosa, biryani, dessert…"
          required
          maxLength={100}
          value={query}
          onChange={(event) => setQuery(event.target.value)}
        />
        <button className="quiet" disabled={searching}>
          {searching ? 'Searching…' : 'Search'}
        </button>
      </form>
      <div role="alert" className="error">
        {error}
      </div>
      {found?.length === 0 && <p>Nothing open nearby matches that and your food profile. Try another dish.</p>}
      {found?.map((restaurant) => (
        <div key={restaurant.id} className="menu">
          <h3>
            {restaurant.name} <small>{restaurant.eta_minutes} min</small>
          </h3>
          <ul>
            {restaurant.matching_dishes.slice(0, 5).map((dish) => {
              const inCart = cart?.items.find((item) => item.dish_id === dish.id)?.qty ?? 0
              return (
                <li key={dish.id}>
                  <span className="dish">{dish.name}</span>
                  <span className="price">{rupees(dish.price)}</span>
                  <button
                    className="quiet"
                    aria-label={`Add ${dish.name} from ${restaurant.name}`}
                    disabled={busy || inCart >= 50}
                    onClick={() => onAdd(dish, inCart + 1, restaurant)}
                  >
                    {inCart ? `Add (${inCart})` : 'Add'}
                  </button>
                </li>
              )
            })}
          </ul>
        </div>
      ))}
    </section>
  )
}

function Question({ text, yes, no, onAnswer }) {
  const dialog = useRef(null)
  useEffect(() => dialog.current.showModal(), [])
  return (
    <dialog ref={dialog} onClose={() => onAnswer(dialog.current.returnValue === 'yes')}>
      <form method="dialog">
        <p>{text}</p>
        <div className="actions">
          <button className="primary" value="yes">
            {yes}
          </button>
          <button className="quiet" value="no">
            {no}
          </button>
        </div>
      </form>
    </dialog>
  )
}

export default function CartPage({ cart, address, busy, onQuantity, onAdded, onOrdered, onEditProfile }) {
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

  const add = async (dish, qty, restaurant) => {
    setError('')
    const body = { dish_id: dish.id, qty }
    try {
      if (cart?.restaurant_id && cart.restaurant_id !== restaurant.id) {
        const text = `Your cart has food from another restaurant. Replace it with ${dish.name} from ${restaurant.name}?`
        if (!(await ask(text, 'Replace cart', 'Keep my cart'))) return
        body.replace_cart = true
      }
      onAdded(await api('/api/cart/items', 'POST', body))
    } catch (problem) {
      setError(problem.message)
    }
  }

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
    <div className="page cart-page">
      <h1>Your cart</h1>
      <div className="cart-columns">
        <div>
          {cart?.items.length ? (
            <CartItems cart={cart} busy={locked} onQuantity={onQuantity} />
          ) : (
            <p className="nothing">
              {cart ? 'Your cart is empty. Search below, or ' : 'Loading your cart…'}
              {cart && <a href="#/chat">ask Genie to choose</a>}
            </p>
          )}
          <AddFood cart={cart} busy={locked} onAdd={add} />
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
