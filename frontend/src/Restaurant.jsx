import { useState } from 'react'
import Food, { baseName, groundOf } from './Food.jsx'
import { rupees } from './format.js'
import { Star, VegMark } from './Icon.jsx'
import { allergenName } from './ProfileFields.jsx'
import Quantity from './Quantity.jsx'
import { useResource } from './useResource.js'

const SPICE = ['', '', '', 'Medium spicy', 'Spicy', 'Very spicy']

function blockedBecause(dish, profile) {
  if (dish.blocked_reason === 'DIET_BLOCKED') return "Doesn't fit your diet"
  const found = dish.allergens.filter((name) => profile.allergens.includes(name))
  return `Contains ${found.map(allergenName).join(' and ') || 'something you avoid'}`
}

/** Group sizes and specials under the dish they belong to, best rated first. */
function sections(dishes) {
  const groups = Map.groupBy(dishes, (dish) => baseName(dish.name))
  const best = (rows) => Math.max(...rows.map((dish) => dish.rating))
  return [...groups]
    .map(([name, rows]) => [name, rows.toSorted((a, b) => a.price - b.price || a.name.localeCompare(b.name))])
    .toSorted((a, b) => best(b[1]) - best(a[1]))
}

export default function Restaurant({ id, profile, version, quantities, busy, onAsk, onQuantity }) {
  const { data, error, retry } = useResource(`/api/restaurants/${encodeURIComponent(id)}/menu`, version)
  const [find, setFind] = useState('')

  if (!data)
    return (
      <div className="wide">
        {error ? (
          <div className="none">
            <p className="error">{error}</p>
            <button className="quiet" onClick={retry}>
              Try again
            </button>
          </div>
        ) : (
          <p>Loading the menu…</p>
        )}
      </div>
    )

  const { restaurant, dishes, warnings } = data
  const wanted = find.trim().toLowerCase()
  const menu = sections(dishes.filter((dish) => dish.allowed && dish.name.toLowerCase().includes(wanted)))
  const blocked = dishes.filter((dish) => !dish.allowed)
  const allowed = dishes.filter((dish) => dish.allowed)
  const shown = [...new Set((allowed.length ? allowed : dishes).map((dish) => baseName(dish.name)))].slice(0, 3)

  return (
    <div className="wide restaurant">
      <a className="link" href="#/">
        All restaurants
      </a>
      <div className="restaurant-head" style={{ background: groundOf(shown[0]) }}>
        <div>
          <h1>{restaurant.name}</h1>
          <p>
            {restaurant.cuisine}, {restaurant.city}
          </p>
          <p className="facts">
            <Star rating={restaurant.rating} />
            <span>{restaurant.eta_minutes} min</span>
          </p>
          <button
            className="dark"
            disabled={busy || !restaurant.is_open}
            onClick={() => onAsk(`What's good at ${restaurant.name}?`)}
          >
            Ask Genie what's good here
          </button>
        </div>
        <div className="spread">
          {shown.map((name) => (
            <Food key={name} name={name} />
          ))}
        </div>
      </div>
      {!restaurant.is_open && <p className="closed-note">Closed right now, so you can look but not order.</p>}
      {warnings.map((warning) => (
        <p key={warning} className="warning">
          {warning}
        </p>
      ))}
      <input
        className="menu-find"
        type="search"
        aria-label="Search this menu"
        placeholder="Search this menu"
        value={find}
        onChange={(event) => setFind(event.target.value)}
      />
      {menu.length === 0 && (
        <p className="none">
          {wanted ? `No dish here matches “${find.trim()}”.` : 'Nothing on this menu fits your diet and allergies.'}
        </p>
      )}
      {menu.map(([name, rows]) => (
        <section key={name} className="course" aria-label={name}>
          <Food name={name} />
          <div>
            <h2>{name}</h2>
            <ul>
              {rows.map((dish) => (
                <li key={dish.id}>
                  <VegMark type={dish.veg_type} />
                  <div>
                    <p className="dish">{dish.name}</p>
                    <p className="facts">
                      <Star rating={dish.rating} />
                      {SPICE[dish.spice_level] && <span className="hot">{SPICE[dish.spice_level]}</span>}
                      {dish.allergens.length > 0 && (
                        <span>Contains {dish.allergens.map(allergenName).join(', ')}</span>
                      )}
                    </p>
                  </div>
                  <span className="price">{rupees(dish.price)}</span>
                  {restaurant.is_open && (
                    <Quantity
                      dish={{ ...dish, restaurant: restaurant.name }}
                      qty={quantities[dish.id]}
                      disabled={busy}
                      onQuantity={onQuantity}
                    />
                  )}
                </li>
              ))}
            </ul>
          </div>
        </section>
      ))}
      {blocked.length > 0 && !wanted && (
        <details className="blocked">
          <summary>
            {blocked.length} {blocked.length === 1 ? 'dish' : 'dishes'} hidden to match your food profile
          </summary>
          <ul>
            {blocked.map((dish) => (
              <li key={dish.id}>
                <span>{dish.name}</span> <small>{blockedBecause(dish, profile)}</small>
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  )
}
