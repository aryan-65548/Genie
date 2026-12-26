import { useState } from 'react'
import Food from './Food.jsx'
import { STEPS, rupees } from './format.js'
import { Star, VegMark } from './Icon.jsx'
import Feast from './Feast.jsx'
import Quantity from './Quantity.jsx'
import { useResource } from './useResource.js'

const CUISINES = [
  ['Biryani', 'Hyderabadi Biryani'],
  ['South Indian', 'Mysore Dosa'],
  ['North Indian', 'Paneer Butter Masala'],
  ['Chinese', 'Noodles'],
  ['Street Food', 'Pani Puri'],
  ['Seafood', 'Fish'],
  ['Healthy', 'Salad'],
  ['Desserts', 'Gulab Jamun'],
]
const SORTS = {
  rating: ['Top rated', (a, b) => b.rating - a.rating],
  time: ['Fastest', (a, b) => a.eta_minutes - b.eta_minutes],
  price: ['Lowest price', (a, b) => a.price_from - b.price_from],
}
export const NO_FILTERS = { cuisine: '', rated: false, quick: false, cheap: false, veg: false, sort: 'rating' }

function Hero({ profile, busy, onAsk }) {
  const [wish, setWish] = useState('')
  const ideas =
    profile.diet === 'nonveg'
      ? ['Spicy biryani under ₹300', 'Dinner in 30 minutes', 'Kuch meetha khilao']
      : ['Spicy paneer under ₹300', 'Dinner in 30 minutes', 'Kuch meetha khilao']
  return (
    <section className="hero leaf">
      <div className="hero-in">
        <div className="hero-ask">
          <div>
            {profile.name && <p className="hello">Hi {profile.name}!</p>}
            <h1>
              Tell Genie what you feel <span className="scribble">like eating</span>
            </h1>
          </div>
          <form
            className="composer-row"
            onSubmit={(event) => {
              event.preventDefault()
              onAsk(wish)
            }}
          >
            <input
              aria-label="Tell Genie what you want"
              placeholder="Something spicy, under ₹300, in 30 minutes"
              maxLength={1000}
              required
              value={wish}
              onChange={(event) => setWish(event.target.value)}
            />
            <button className="primary" disabled={busy}>
              Ask Genie
            </button>
          </form>
          <div className="ideas">
            {ideas.map((idea) => (
              <button key={idea} disabled={busy} onClick={() => onAsk(idea)}>
                {idea}
              </button>
            ))}
          </div>
        </div>
        <Feast mood={busy ? 'thinking' : 'idle'} />
      </div>
    </section>
  )
}

function Usual({ version, busy, onAsk }) {
  const { data } = useResource('/api/usual', version)
  const usual = data?.usuals.find((one) => one.is_open && one.items.every((item) => item.allowed))
  if (!usual) return null
  return (
    <section className="usual">
      <Food name={usual.items[0].name} />
      <div>
        <h2>Your usual from {usual.restaurant}?</h2>
        <p>
          {usual.items.map((item) => `${item.qty} × ${item.name}`).join(', ')} for {rupees(usual.total)}
        </p>
      </div>
      <button className="primary" disabled={busy} onClick={() => onAsk(`My usual from ${usual.restaurant}`)}>
        Order it again
      </button>
    </section>
  )
}

/** Shows what ordering from an assistant looks like. */
function FromClaude({ onConnect }) {
  return (
    <section className="from-claude">
      <div>
        <h2>Order without leaving Claude</h2>
        <p>Paste one link, sign in, and Claude can order for you. Your diet, allergies and cart come along.</p>
        <button className="dark" onClick={onConnect}>
          Connect Claude
        </button>
      </div>
      <figure aria-label="An example chat in Claude">
        <p className="bubble you">Something creamy under ₹300, no peanuts</p>
        <div className="bubble">
          <Food name="Paneer Butter Masala" />
          <p>
            Paneer Butter Masala, ₹272, in about 32 minutes. No peanuts. <strong>Shall I order it?</strong>
          </p>
        </div>
        <p className="bubble you">Yes!</p>
      </figure>
    </section>
  )
}

function Facts({ restaurant }) {
  return (
    <p className="facts">
      <Star rating={restaurant.rating} />
      <span>{restaurant.eta_minutes} min</span>
      <span>From {rupees(restaurant.price_from)}</span>
    </p>
  )
}

function RestaurantCard({ restaurant }) {
  return (
    <a className={`card ${restaurant.is_open ? '' : 'closed'}`} href={`#/restaurant/${restaurant.id}`}>
      <Food name={restaurant.matching_dishes[0].name} />
      {!restaurant.is_open && <em>Closed now</em>}
      <h3>{restaurant.name}</h3>
      <p>{restaurant.cuisine}</p>
      <Facts restaurant={restaurant} />
    </a>
  )
}

/** One restaurant in the search results, with the dishes that matched. */
function Match({ restaurant, quantities, busy, onQuantity }) {
  return (
    <section className="match">
      <header>
        <a href={`#/restaurant/${restaurant.id}`}>
          <h3>{restaurant.name}</h3>
        </a>
        <Facts restaurant={restaurant} />
      </header>
      <ul>
        {restaurant.matching_dishes.slice(0, 4).map((dish) => (
          <li key={dish.id}>
            <Food name={dish.name} />
            <div>
              <VegMark type={dish.veg_type} />
              <p className="dish">{dish.name}</p>
              <p className="price">{rupees(dish.price)}</p>
            </div>
            {restaurant.is_open ? (
              <Quantity
                dish={{ ...dish, restaurant: restaurant.name }}
                qty={quantities[dish.id]}
                disabled={busy}
                onQuantity={onQuantity}
              />
            ) : (
              <small>Closed</small>
            )}
          </li>
        ))}
      </ul>
    </section>
  )
}

export default function Browse({
  query,
  profile,
  version,
  filters,
  onFilters,
  quantities,
  order,
  busy,
  onAsk,
  onConnect,
  onQuantity,
}) {
  const params = new URLSearchParams()
  if (query) params.set('q', query)
  if (filters.cuisine) params.set('cuisine', filters.cuisine)
  if (filters.rated) params.set('min_rating', 4)
  if (filters.quick) params.set('max_eta', 30)
  if (filters.cheap) params.set('max_price', 200)
  if (filters.veg) params.set('veg', true)
  const { data, error, retry } = useResource(`/api/restaurants${params.size ? `?${params}` : ''}`, version)
  // Some cities have no restaurant for a cuisine, and a shortcut to an empty page helps nobody.
  const { data: everything } = useResource('/api/restaurants', version)
  const cuisines = CUISINES.filter(([name]) => !everything || everything.some((row) => row.cuisine === name))
  // Closed restaurants go last, whatever the order.
  const rows = data?.toSorted((a, b) => b.is_open - a.is_open || SORTS[filters.sort][1](a, b))
  const set = (patch) => onFilters({ ...filters, ...patch })
  const choices = [
    ['rated', 'Rated 4 or more'],
    ['quick', 'Under 30 min'],
    ['cheap', 'Under ₹200'],
    ...(['nonveg', 'eggetarian'].includes(profile.diet) ? [['veg', 'Veg only']] : []),
  ]
  const filtered = filters.cuisine || choices.some(([key]) => filters[key])

  return (
    <>
      {!query && <Hero profile={profile} busy={busy} onAsk={onAsk} />}
      <div className="wide">
        {!query && (
          <>
            {order && (
              <a className="order-link" href={`#/orders/${order.id}`}>
                <strong>{STEPS[order.status]}</strong>
                <span>Track your order</span>
              </a>
            )}
            <Usual version={`${version} ${order?.id}`} busy={busy} onAsk={onAsk} />
            <section aria-labelledby="cuisines">
              <h2 id="cuisines">What's on your mind?</h2>
              <div className="cuisines">
                {cuisines.map(([name, dish]) => (
                  <button
                    key={name}
                    aria-pressed={filters.cuisine === name}
                    onClick={() => set({ cuisine: filters.cuisine === name ? '' : name })}
                  >
                    <Food name={dish} />
                    {name}
                  </button>
                ))}
              </div>
            </section>
            <FromClaude onConnect={onConnect} />
          </>
        )}
        <section aria-labelledby="places">
          {query ? (
            <h1 id="places">Results for “{query}”</h1>
          ) : (
            <h2 id="places">
              {filters.cuisine || 'Restaurants'} in {profile.city}
            </h2>
          )}
          <div className="filters">
            {choices.map(([key, label]) => (
              <button key={key} aria-pressed={filters[key]} onClick={() => set({ [key]: !filters[key] })}>
                {label}
              </button>
            ))}
            <label>
              Sort by
              <select value={filters.sort} onChange={(event) => set({ sort: event.target.value })}>
                {Object.entries(SORTS).map(([key, [label]]) => (
                  <option key={key} value={key}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
          </div>
          <p className="quiet-line" role="status">
            {rows &&
              rows.length > 0 &&
              `${rows.length} ${rows.length === 1 ? 'place' : 'places'} with food that fits your diet and allergies`}
          </p>
          {error && !rows && (
            <div className="none">
              <p className="error">{error}</p>
              <button className="quiet" onClick={retry}>
                Try again
              </button>
            </div>
          )}
          {!rows && !error && (
            <div className="cards" aria-label="Loading restaurants">
              {Array.from({ length: 8 }, (_, index) => (
                <div key={index} className="card waiting" />
              ))}
            </div>
          )}
          {rows?.length === 0 && (
            <div className="none">
              <p>
                {query ? `Nothing nearby matches “${query}” and your food profile.` : 'No restaurant fits all of these.'}
              </p>
              <div className="actions">
                {filtered && (
                  <button className="primary" onClick={() => onFilters(NO_FILTERS)}>
                    Clear filters
                  </button>
                )}
                {query && (
                  <button className="quiet" disabled={busy} onClick={() => onAsk(query)}>
                    Ask Genie instead
                  </button>
                )}
              </div>
            </div>
          )}
          {rows &&
            (query ? (
              <div className="matches">
                {rows.map((row) => (
                  <Match
                    key={row.id}
                    restaurant={row}
                    quantities={quantities}
                    busy={busy}
                    onQuantity={onQuantity}
                  />
                ))}
              </div>
            ) : (
              <div className="cards">
                {rows.map((row) => (
                  <RestaurantCard key={row.id} restaurant={row} />
                ))}
              </div>
            ))}
        </section>
      </div>
    </>
  )
}
