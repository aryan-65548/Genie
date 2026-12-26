// Dishes drawn in the same ink as the plate. One drawing serves a family of dishes, recoloured for each.
const INK = '#14261b'
const line = { fill: 'none', stroke: INK, strokeWidth: 3, strokeLinecap: 'round', strokeLinejoin: 'round' }
const shape = (fill) => ({ ...line, fill })

const Dish = () => (
  <>
    <ellipse cx="80" cy="86" rx="66" ry="24" {...shape('#fff')} />
    <ellipse cx="80" cy="84" rx="50" ry="16" fill="#eef3ec" />
  </>
)
const Leaf = ({ x, y, turn = 0 }) => (
  <path d="M0 0q7-9 15-3q-5 9-15 3Z" transform={`translate(${x} ${y}) rotate(${turn})`} {...shape('#5a9e4b')} strokeWidth="2" />
)
const Cup = ({ x, y, fill }) => (
  <g transform={`translate(${x} ${y})`}>
    <path d="M-15 0q1 16 9 17h12q8-1 9-17Z" {...shape('#dfe6e1')} />
    <ellipse rx="15" ry="5.5" {...shape(fill)} />
  </g>
)

function Curry({ sauce, bits, bowl = '#b5562c', round, cream }) {
  const spots = [[56, 58], [76, 52], [98, 56], [68, 67], [90, 68]]
  return (
    <>
      <path d="M22 58q2 46 44 48h28q42-2 44-48Z" {...shape(bowl)} />
      <path d="M22 60q-12-1-13 8t12 9M138 60q12-1 13 8t-12 9" {...line} />
      <ellipse cx="80" cy="58" rx="58" ry="20" {...shape(sauce)} />
      {spots.map(([x, y], i) =>
        round ? (
          <circle key={i} cx={x} cy={y} r="8" {...shape(bits)} strokeWidth="2.4" />
        ) : (
          <rect key={i} x={x - 9} y={y - 6} width="18" height="12" rx="4" transform={`rotate(${i * 23 - 30} ${x} ${y})`} {...shape(bits)} strokeWidth="2.4" />
        ),
      )}
      {cream && <path d="M44 63q10 9 22 8M104 48q10 2 14 8" {...line} stroke="#fff4dc" strokeWidth="4" />}
      <Leaf x={106} y={64} turn={-20} />
    </>
  )
}

function Mound({ rice, bits, top }) {
  const grains = [[58, 66, 20], [70, 52, -40], [84, 46, 10], [98, 58, 60], [66, 78, -10], [84, 66, 35], [104, 74, -30], [90, 82, 5], [50, 78, 50]]
  return (
    <>
      <path d="M32 82q8-48 48-50q40 2 48 50q-48 18-96 0Z" {...shape(rice)} />
      {grains.map(([x, y, turn], i) => (
        <path key={i} d="M-4 0h8" transform={`translate(${x} ${y}) rotate(${turn})`} {...line} stroke={i % 3 ? INK : bits} strokeWidth={i % 3 ? 1.8 : 5} />
      ))}
      {top}
    </>
  )
}

const DRAWINGS = {
  curry: Curry,
  rice: (props) => (
    <>
      <Dish />
      <Mound {...props} top={<Leaf x={78} y={36} turn={-15} />} />
    </>
  ),
  biryani: ({ topping }) => (
    <>
      <g transform="translate(12 -8) scale(.85)">
        <Mound rice="#f6c65b" bits="#d8742a" />
      </g>
      {topping === 'leg' && (
        <>
          <path d="M66 34q18-20 32-4q8 14-10 20q-16 2-22-16Z" {...shape('#b65b2a')} />
          <path d="M66 36l-14 8m0 0q-6-3-7 3t6 5q0 6 5 4t1-7" {...shape('#fff')} />
        </>
      )}
      {topping === 'egg' && (
        <>
          <ellipse cx="80" cy="34" rx="17" ry="13" {...shape('#fff')} />
          <circle cx="82" cy="34" r="7" {...shape('#ffb71b')} />
        </>
      )}
      {topping === 'paneer' && (
        <>
          <rect x="58" y="28" width="20" height="17" rx="3" {...shape('#fff6e0')} />
          <rect x="82" y="24" width="20" height="17" rx="3" transform="rotate(14 92 32)" {...shape('#fff6e0')} />
        </>
      )}
      {!topping && <Leaf x={74} y={30} turn={-10} />}
      <path d="M28 62q-10 42 26 46h52q36-4 26-46Z" {...shape('#9c4a26')} />
      <path d="M22 62h116" {...line} strokeWidth="8" />
      <path d="M22 62h116" {...line} stroke="#c9693a" strokeWidth="3" />
      <path d="M44 82q36 9 72 0" {...line} stroke="#f0b27a" />
    </>
  ),
  dosa: ({ filling }) => (
    <>
      <Dish />
      <path d="M16 74L118 34q18-3 18 11q0 9-12 15L38 96q-22 3-22-22Z" {...shape('#e9a03b')} />
      <path d="M38 96q12-6 6-18q-6-10-16-8" {...shape(filling)} />
      <path d="M62 66l8 11M82 58l8 11M102 50l8 11" {...line} stroke="#a65f17" />
      <Cup x={112} y={76} fill="#f4f7ef" />
      <Cup x={80} y={90} fill="#d8542a" />
    </>
  ),
  idli: () => (
    <>
      <Dish />
      {[[50, 74], [84, 66], [70, 88]].map(([x, y]) => (
        <g key={x}>
          <path d={`M${x - 22} ${y}q1-15 22-15t22 15q-2 11-22 11t-22-11Z`} {...shape('#fff')} />
          <path d={`M${x - 10} ${y - 6}h2M${x + 4} ${y - 8}h2M${x} ${y}h2`} {...line} strokeWidth="2" />
        </g>
      ))}
      <Cup x={116} y={72} fill="#dd6b2a" />
    </>
  ),
  vada: () => (
    <>
      <Dish />
      {[[52, 76], [92, 70], [74, 90]].map(([x, y]) => (
        <g key={x}>
          <ellipse cx={x} cy={y} rx="23" ry="15" {...shape('#c9772b')} />
          <ellipse cx={x} cy={y - 2} rx="7" ry="4" {...shape('#eef3ec')} />
        </g>
      ))}
      <Cup x={122} y={76} fill="#f4f7ef" />
    </>
  ),
  noodles: () => (
    <>
      <path d="M100 10L84 58M114 14L92 58" {...line} strokeWidth="5" stroke="#8a4b22" />
      <path d="M34 58q4-26 24-22q8-14 24-6q18-8 26 8q18 0 18 20Z" {...shape('#f4c45a')} />
      <path d="M44 56q4-14 16-10t14 10M66 54q4-18 18-12t10 14M92 56q2-14 14-10t10 10" {...line} strokeWidth="2.4" />
      <path d="M56 40l10 4M98 40l-8 6" {...line} stroke="#5a9e4b" strokeWidth="5" />
      <path d="M22 58h116q-4 44-42 48H64q-38-4-42-48Z" {...shape('#c5341f')} />
      <path d="M38 76q42 10 84 0" {...line} stroke="#ffd982" />
    </>
  ),
  thali: () => (
    <>
      <ellipse cx="80" cy="66" rx="72" ry="44" {...shape('#dfe6e1')} />
      <ellipse cx="80" cy="64" rx="63" ry="37" {...line} strokeWidth="1.8" />
      <circle cx="46" cy="50" r="14" {...shape('#e08a2a')} />
      <circle cx="80" cy="40" r="13" {...shape('#6fa84f')} />
      <circle cx="113" cy="50" r="14" {...shape('#a53c24')} />
      <path d="M36 78q8-18 26-14t18 18q-22 16-44-4Z" {...shape('#fff')} />
      <circle cx="104" cy="80" r="17" {...shape('#eab66a')} />
      <path d="M97 76l4 3M108 74l3 4M102 87l5-2" {...line} stroke="#a65f17" />
    </>
  ),
  fish: () => (
    <>
      <Dish />
      <path d="M22 76q34-36 78-10q8 4 12 8l22-14q-5 16 0 30l-22-10q-46 32-90-4Z" {...shape('#e08a3a')} />
      <circle cx="42" cy="72" r="3" fill={INK} />
      <path d="M56 64q7 11 0 24M72 60q7 13 0 30M88 63q6 11 0 23" {...line} stroke="#8a3f14" />
      <circle cx="122" cy="98" r="11" {...shape('#ffe066')} />
      <path d="M122 88v20M113 93l18 10M131 93l-18 10" {...line} strokeWidth="1.8" />
    </>
  ),
  salad: ({ top, dots }) => (
    <>
      <path d="M30 60q-6-22 14-22q6-18 24-10q14-14 28 0q18-4 20 14q18 0 14 18Z" {...shape('#7dba57')} />
      <path d="M48 52q8-8 6-14M74 50q0-12 8-18M108 52q-6-8-2-14" {...line} strokeWidth="2.2" />
      {[[56, 50], [84, 42], [104, 52]].map(([x, y]) => (
        <circle key={x} cx={x} cy={y} r="8" {...shape(dots)} strokeWidth="2.4" />
      ))}
      <path d="M62 34l18-6 6 10-18 7ZM94 30l14 5-4 11-14-5Z" {...shape(top)} strokeWidth="2.4" />
      <path d="M22 60h116q-4 42-42 46H64q-38-4-42-46Z" {...shape('#f7f1e3')} />
      <path d="M40 78q40 9 80 0" {...line} stroke="#7dba57" />
    </>
  ),
  sweets: ({ ball, syrup }) => (
    <>
      <ellipse cx="80" cy="60" rx="58" ry="20" {...shape(syrup)} />
      {[[52, 54], [80, 48], [108, 54], [66, 64], [94, 64]].map(([x, y]) => (
        <g key={x}>
          <circle cx={x} cy={y} r="15" {...shape(ball)} />
          <path d={`M${x - 7} ${y - 6}q4-4 8-3`} {...line} stroke="#fff" strokeWidth="2.6" />
        </g>
      ))}
      <path d="M22 62q3 42 44 44h28q41-2 44-44q-24 18-58 18t-58-18Z" {...shape('#fff')} />
      <path d="M38 84q42 12 84 0" {...line} stroke="#ffb71b" />
    </>
  ),
  custard: () => (
    <>
      <path d="M46 34h68l-10 50q-24 12-48 0Z" {...shape('#ffe39a')} />
      <ellipse cx="80" cy="34" rx="34" ry="11" {...shape('#fff0bd')} />
      {[[64, 32, '#c5341f'], [80, 28, '#7dba57'], [94, 34, '#8b3f8f'], [78, 38, '#c5341f']].map(([x, y, fill]) => (
        <circle key={x + fill} cx={x} cy={y} r="6" {...shape(fill)} strokeWidth="2.4" />
      ))}
      <path d="M80 90v12M58 106h44" {...line} strokeWidth="4" />
    </>
  ),
  blocks: ({ fill, side, dots }) => (
    <>
      <Dish />
      {[[34, 62], [78, 66], [56, 36]].map(([x, y]) => (
        <g key={x}>
          <path d={`M${x} ${y}l12-9h36l-10 9Z`} {...shape(fill)} />
          <path d={`M${x} ${y}h38v20H${x}Z`} {...shape(side)} />
          <path d={`M${x + 38} ${y}l10-9v19l-10 10Z`} {...shape(side)} />
          <path d={`M${x + 9} ${y + 8}h1M${x + 20} ${y + 12}h1M${x + 29} ${y + 6}h1`} {...line} stroke={dots} strokeWidth="5" />
        </g>
      ))}
    </>
  ),
  bun: ({ filling, side }) => (
    <>
      <Dish />
      <path d="M40 82q0 12 14 12h40q14 0 14-12Z" {...shape('#d98a35')} />
      <path d="M34 72q10-8 18 0t18 0t18 0t18 0t8 4q-2 9-10 8H42q-10 0-8-12Z" {...shape('#6fa84f')} />
      <path d="M40 62h70v11H40Z" {...shape(filling)} />
      <path d="M36 62q0-34 38-34t38 34Z" {...shape('#eaa24a')} />
      <path d="M50 46q8-10 20-11" {...line} stroke="#ffd79a" strokeWidth="4" />
      {side && <Cup x={128} y={78} fill={side} />}
    </>
  ),
  puri: ({ inside }) => (
    <>
      <Dish />
      {[[46, 78], [78, 86], [66, 60]].map(([x, y]) => (
        <g key={x}>
          <circle cx={x} cy={y} r="18" {...shape('#e6a546')} />
          <path d={`M${x - 9} ${y - 6}q9-9 18 0q-2 9-9 9t-9-9Z`} {...shape(inside)} strokeWidth="2.4" />
        </g>
      ))}
      <Cup x={116} y={70} fill="#6fa84f" />
    </>
  ),
  roll: () => (
    <>
      <Dish />
      <g transform="rotate(-24 80 62)">
        <path d="M24 46h84q14 0 14 17t-14 17H24q-10-17 0-34Z" {...shape('#e9b25c')} />
        <ellipse cx="110" cy="63" rx="11" ry="17" {...shape('#f6dfb0')} />
        <path d="M106 56h1M113 62h1M107 70h1" {...line} stroke="#c5341f" strokeWidth="6" />
        <path d="M22 44h48l-7 9 7 9-7 9 7 11H22q-10-19 0-38Z" {...shape('#fff')} />
        <path d="M32 56h22M32 66h18" {...line} stroke="#c8d6c6" />
      </g>
    </>
  ),
  bread: ({ puffed, side }) => (
    <>
      <Dish />
      <ellipse cx="62" cy="76" rx="40" ry={puffed ? 26 : 17} {...shape('#eab66a')} />
      <ellipse cx="72" cy={puffed ? 60 : 66} rx="40" ry={puffed ? 27 : 17} {...shape('#f3c67c')} />
      <path d="M52 62q6-4 12 0M74 56q7-3 12 2M66 72q6-3 11 0M90 68q5-2 8 1" {...line} stroke="#a65f17" />
      <Cup x={122} y={78} fill={side} />
    </>
  ),
}

// First match wins, so the more particular names come first.
const DISHES = [
  [/hyderabadi|mutton biryani/i, 'biryani', { topping: 'leg' }],
  [/egg biryani/i, 'biryani', { topping: 'egg' }],
  [/paneer biryani/i, 'biryani', { topping: 'paneer' }],
  [/biryani/i, 'biryani', {}],
  [/mysore/i, 'dosa', { filling: '#c5341f' }],
  [/dosa/i, 'dosa', { filling: '#f2cf63' }],
  [/idli/i, 'idli', {}],
  [/vada pav/i, 'bun', { filling: '#e2b13c' }],
  [/dabeli/i, 'bun', { filling: '#a53c24' }],
  [/pav bhaji/i, 'bun', { filling: '#ffe39a', side: '#d8542a' }],
  [/vada/i, 'vada', {}],
  [/noodle/i, 'noodles', {}],
  [/thali/i, 'thali', {}],
  [/fish/i, 'fish', {}],
  [/salad/i, 'salad', { top: '#fff6e0', dots: '#d8542a' }],
  [/sprout/i, 'salad', { top: '#e2b13c', dots: '#c5341f' }],
  [/chicken bowl/i, 'salad', { top: '#c9772b', dots: '#ffb71b' }],
  [/gulab/i, 'sweets', { ball: '#8a3f14', syrup: '#f0b27a' }],
  [/rasmalai/i, 'sweets', { ball: '#fff0bd', syrup: '#ffe39a' }],
  [/custard/i, 'custard', {}],
  [/brownie/i, 'blocks', { fill: '#7a4326', side: '#5b2e17', dots: '#c9905f' }],
  [/chikki/i, 'blocks', { fill: '#e6a546', side: '#c9772b', dots: '#fff0bd' }],
  [/pani puri/i, 'puri', { inside: '#6fa84f' }],
  [/bhel/i, 'rice', { rice: '#ecc27a', bits: '#c5341f' }],
  [/roll/i, 'roll', {}],
  [/bhature/i, 'bread', { puffed: true, side: '#a5602a' }],
  [/paratha/i, 'bread', { side: '#f4f7ef' }],
  [/lemon/i, 'rice', { rice: '#f7d64a', bits: '#8a4b22' }],
  [/schezwan/i, 'rice', { rice: '#ee9a62', bits: '#c5341f' }],
  [/fried rice/i, 'rice', { rice: '#f6dfa4', bits: '#5a9e4b' }],
  [/khichdi/i, 'rice', { rice: '#e9c868', bits: '#5a9e4b' }],
  [/upma/i, 'rice', { rice: '#f5e6c0', bits: '#d8742a' }],
  [/rice/i, 'rice', { rice: '#fffaf0', bits: '#8a4b22' }],
  [/dal makhani/i, 'curry', { sauce: '#6d3320', bits: '#8d4a2e', round: true, cream: true }],
  [/butter masala/i, 'curry', { sauce: '#ee7a35', bits: '#fff6e0', cream: true }],
  [/kadai paneer/i, 'curry', { sauce: '#c2481f', bits: '#fff6e0', bowl: '#3e4a43' }],
  [/chilli paneer/i, 'curry', { sauce: '#8f2a18', bits: '#ffe9c4', bowl: '#f7f1e3' }],
  [/butter chicken/i, 'curry', { sauce: '#ee7a35', bits: '#c9662a', cream: true }],
  [/manchurian/i, 'curry', { sauce: '#7a3018', bits: '#b65b2a', round: true, bowl: '#f7f1e3' }],
  [/kung pao/i, 'curry', { sauce: '#8f2a18', bits: '#e0a04a', bowl: '#f7f1e3' }],
  [/prawn/i, 'curry', { sauce: '#e9a03b', bits: '#f58a6c', round: true }],
  [/crab/i, 'curry', { sauce: '#c2481f', bits: '#f0633f', round: true, bowl: '#3e4a43' }],
]
const OTHER = [null, 'curry', { sauce: '#a53c24', bits: '#8a4b22' }]
const GROUNDS = ['#ffe2a0', '#d9ecc8', '#ffd0be', '#cfe5ea', '#f6d3de']

const find = (name) => DISHES.findIndex(([pattern]) => pattern.test(name))
export const groundOf = (name) => GROUNDS[(find(name) + 1) % GROUNDS.length]
export const baseName = (name) => name.replace(/\s*\(.*$/, '')

/** A drawing of the dish. It decorates text that already names the dish, so screen readers skip it. */
export default function Food({ name, className = '' }) {
  const [, kind, props] = DISHES[find(name)] ?? OTHER
  const Drawing = DRAWINGS[kind]
  return (
    <span className={`food ${className}`} style={{ background: groundOf(name) }} aria-hidden="true">
      <svg viewBox="0 0 160 120">
        <Drawing {...props} />
      </svg>
    </span>
  )
}
