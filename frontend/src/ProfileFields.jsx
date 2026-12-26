const CITIES = ['Bengaluru', 'Chennai', 'Delhi', 'Hyderabad', 'Mumbai', 'Pune']
export const DIETS = { veg: 'Veg', jain: 'Jain', eggetarian: 'Eggetarian', nonveg: 'Non-veg' }
const ALLERGENS = ['dairy', 'egg', 'gluten', 'peanut', 'shellfish', 'soy', 'tree_nut']

export const allergenName = (value) => value.replace('_', ' ')
export const NEW_PROFILE = { name: '', diet: 'veg', allergens: [], city: 'Bengaluru', address_line: '' }

export function NameField({ value, onChange }) {
  return (
    <label className="field">
      <span>
        Your name <small>(optional)</small>
      </span>
      <input maxLength={60} autoComplete="name" value={value} onChange={(e) => onChange(e.target.value)} />
    </label>
  )
}

export default function ProfileFields({ value, onChange, withBudget = false }) {
  const set = (patch) => onChange({ ...value, ...patch })
  const toggle = (name) =>
    set({
      allergens: value.allergens.includes(name)
        ? value.allergens.filter((item) => item !== name)
        : [...value.allergens, name],
    })
  // Keeps an allergen that was saved some other way visible, so saving never drops it silently.
  const choices = [...new Set([...ALLERGENS, ...value.allergens])]
  const cities = CITIES.includes(value.city) ? CITIES : [value.city, ...CITIES]

  return (
    <>
      <fieldset>
        <legend>I eat</legend>
        <div className="chips">
          {Object.entries(DIETS).map(([id, label]) => (
            <label key={id} className="chip">
              <input type="radio" name="diet" checked={value.diet === id} onChange={() => set({ diet: id })} />
              <span>{label}</span>
            </label>
          ))}
        </div>
      </fieldset>
      <fieldset>
        <legend>I'm allergic to</legend>
        <div className="chips">
          {choices.map((name) => (
            <label key={name} className="chip avoid">
              <input type="checkbox" checked={value.allergens.includes(name)} onChange={() => toggle(name)} />
              <span>{allergenName(name)}</span>
            </label>
          ))}
        </div>
      </fieldset>
      <div className="row">
        <label className="field city">
          City
          <select value={value.city} onChange={(e) => set({ city: e.target.value })}>
            {cities.map((city) => (
              <option key={city}>{city}</option>
            ))}
          </select>
        </label>
        <label className="field">
          Delivery address
          <input
            required
            maxLength={300}
            autoComplete="street-address"
            value={value.address_line}
            onChange={(e) => set({ address_line: e.target.value })}
          />
        </label>
      </div>
      {withBudget && (
        <label className="field">
          Usual budget per order (₹)
          <input
            type="number"
            required
            min="1"
            max="100000"
            value={value.budget}
            onChange={(e) => set({ budget: e.target.value })}
          />
        </label>
      )}
    </>
  )
}
