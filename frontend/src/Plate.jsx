import { useEffect, useRef } from 'react'

// A circle drawn by a slightly unsteady hand.
function wobble(radius, amount, phase) {
  const points = Array.from({ length: 24 }, (_, i) => {
    const angle = (i / 24) * Math.PI * 2
    const r = radius + amount * Math.sin(angle * 3 + phase) + amount * 0.6 * Math.sin(angle * 5 - phase)
    return [160 + r * Math.cos(angle), 150 + r * Math.sin(angle)]
  })
  const middle = (a, b) => `${((a[0] + b[0]) / 2).toFixed(1)} ${((a[1] + b[1]) / 2).toFixed(1)}`
  const curves = points.map((p, i) => `Q${p[0].toFixed(1)} ${p[1].toFixed(1)} ${middle(p, points[(i + 1) % 24])}`)
  return `M${middle(points[23], points[0])}${curves.join('')}Z`
}

const RIM = wobble(122, 1.8, 0.4)
const RIM_AGAIN = wobble(121, 2.4, 2.1)
const WELL = wobble(92, 1.6, 1.2)
const REACH = 11

/** The plate. Its pupils follow the pointer; mood is idle, shy, thinking or happy. */
export default function Plate({ mood = 'idle' }) {
  const eyes = useRef([])

  useEffect(() => {
    let frame = 0
    let event = null
    const move = () => {
      frame = 0
      for (const eye of eyes.current) {
        if (!eye) continue
        const box = eye.getBoundingClientRect()
        const dx = event.clientX - (box.left + box.width / 2)
        const dy = event.clientY - (box.top + box.height / 2)
        const distance = Math.hypot(dx, dy) || 1
        const reach = Math.min(REACH, distance / 12)
        eye.nextElementSibling.style.transform = `translate(${(dx / distance) * reach}px, ${(dy / distance) * reach}px)`
      }
    }
    // A mouse can report far more often than the screen redraws.
    const look = (latest) => {
      event = latest
      frame ||= requestAnimationFrame(move)
    }
    window.addEventListener('pointermove', look, { passive: true })
    window.addEventListener('pointerdown', look, { passive: true })
    return () => {
      cancelAnimationFrame(frame)
      window.removeEventListener('pointermove', look)
      window.removeEventListener('pointerdown', look)
    }
  }, [])

  return (
    <svg className={`plate ${mood}`} viewBox="0 0 320 320" role="img" aria-label="Genie, a smiling plate">
      <ellipse className="plate-shadow" cx="160" cy="306" rx="82" ry="8" />
      <g className="plate-body">
        <g className="ink">
          <path d="M134 268q-3 16-1 31q-9 0-17 3M187 268q3 16 2 31q9 0 16 3" />
          <g className="arm-left">
            <path d="M43 176q-23 6-24-24" />
            <path d="M19 164V96M7 70v18q1 13 12 13t12-13V70M19 70v26" />
          </g>
          <g className="arm-right">
            <path d="M277 176q23 6 24-24" />
            <path d="M301 164V100" />
            <ellipse className="spoon" cx="301" cy="82" rx="12" ry="18" />
          </g>
        </g>
        <path className="rim" d={RIM} />
        <path className="rim-again" d={RIM_AGAIN} />
        <path className="well" d={WELL} />
        <path className="rim-marks" d="M72 82q8-12 18-20M62 98l3-5M252 214q-8 13-18 21M262 198l-3 6" />
        <g className="brows">
          <path d="M104 88q14-12 30-6" />
          <path d="M187 82q16-6 29 6" />
        </g>
        <g className="eyes">
          {[124, 196].map((cx, i) => (
            <g key={cx} className="eye">
              <ellipse
                className="eye-white"
                cx={cx}
                cy="126"
                rx="23"
                ry="27"
                ref={(node) => {
                  eyes.current[i] = node
                }}
              />
              <g className="pupil">
                <circle cx={cx} cy="126" r="11.5" />
                <circle className="glint" cx={cx + 4} cy="121" r="3.6" />
              </g>
            </g>
          ))}
        </g>
        <path className="eyes-shut" d="M102 126q22 17 44 0M174 126q22 17 44 0" />
        <path className="cheeks" d="M82 164q9-6 17 0M221 164q9-6 17 0" />
        <g className="smile">
          <clipPath id="mouth">
            <path d="M112 168q48 13 96 0q-2 56-48 57t-48-57Z" />
          </clipPath>
          <path className="mouth" d="M112 168q48 13 96 0q-2 56-48 57t-48-57Z" />
          <g clipPath="url(#mouth)">
            <path className="teeth" d="M108 160h104v22q-52 10-104 0Z" />
            <ellipse className="tongue" cx="163" cy="222" rx="30" ry="19" />
          </g>
          <path className="mouth-line" d="M112 168q48 13 96 0q-2 56-48 57t-48-57Z" />
        </g>
        <ellipse className="mouth-o" cx="160" cy="192" rx="13" ry="15" />
      </g>
    </svg>
  )
}
