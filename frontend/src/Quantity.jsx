/** "Add", which turns into − 2 + once the dish is in the cart. */
export default function Quantity({ dish, qty, disabled, onQuantity }) {
  if (!qty)
    return (
      <button className="add" aria-label={`Add ${dish.name}`} disabled={disabled} onClick={() => onQuantity(dish, 1)}>
        Add
      </button>
    )
  return (
    <span className="quantity" role="group" aria-label={`Quantity of ${dish.name}`}>
      <button aria-label={`One less ${dish.name}`} disabled={disabled} onClick={() => onQuantity(dish, qty - 1)}>
        −
      </button>
      <output>{qty}</output>
      <button
        aria-label={`One more ${dish.name}`}
        disabled={disabled || qty >= 50}
        onClick={() => onQuantity(dish, qty + 1)}
      >
        +
      </button>
    </span>
  )
}
