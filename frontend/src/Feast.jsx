import Food from './Food.jsx'
import Plate from './Plate.jsx'

// All vegetarian, so the picture suits everyone.
const SPREAD = ['Mysore Dosa', 'Paneer Butter Masala', 'Pani Puri', 'Gulab Jamun', 'Noodles', 'Dabeli']

/** Genie in the middle of a spread of dishes. */
export default function Feast({ mood }) {
  return (
    <div className="feast">
      {SPREAD.map((name) => (
        <Food key={name} name={name} />
      ))}
      <Plate mood={mood} />
    </div>
  )
}
