const PATHS = {
  home: 'M4 11l8-7 8 7v9h-5v-6H9v6H4z',
  genie: 'M4 5h16v11h-9l-5 4v-4H4z',
  cart: 'M3 4h3l2 11h10l2-8H7M9 20h.01M17 20h.01',
  orders: 'M6 3h12v18l-3-2-3 2-3-2-3 2zM9 8h6M9 12h6',
  search: 'M11 4a7 7 0 1 0 0 14 7 7 0 0 0 0-14zM16 16l5 5',
  pin: 'M12 21s7-6.5 7-12a7 7 0 0 0-14 0c0 5.5 7 12 7 12zM12 7a2 2 0 1 0 0 4 2 2 0 0 0 0-4z',
  user: 'M12 4a4 4 0 1 0 0 8 4 4 0 0 0 0-8zM4 21c0-5 3.5-7 8-7s8 2 8 7',
}

export default function Icon({ name }) {
  return (
    <svg className="icon" viewBox="0 0 24 24" aria-hidden="true">
      <path d={PATHS[name]} />
    </svg>
  )
}

export function Star({ rating }) {
  return (
    <span className="rating" aria-label={`Rated ${rating.toFixed(1)} out of 5`}>
      <svg viewBox="0 0 24 24" aria-hidden="true">
        <path d="M12 2.5l2.9 6 6.600.9-4.800 4.600 1.200 6.5-5.9-3.200-5.9 3.200 1.200-6.5L2.5 9.400l6.600-.9z" />
      </svg>
      {rating.toFixed(1)}
    </span>
  )
}

const KINDS = { veg: 'Vegetarian', egg: 'Contains egg', eggetarian: 'Contains egg', nonveg: 'Non-vegetarian' }

/** The square mark every Indian food packet carries. */
export function VegMark({ type }) {
  return <span className={`mark ${type}`} role="img" aria-label={KINDS[type] ?? type} />
}
