import { memo, useEffect, useRef } from 'react'
import { allergenName } from './ProfileFields.jsx'

const STARTERS = [
  'Something spicy under ₹300',
  'A light dinner in 30 minutes',
  'Kuch meetha khilao, 200 ke andar',
]

function describe({ name, arguments: args, result }) {
  const list = (values) => values.filter(Boolean).join(', ')
  switch (name) {
    case 'search_restaurants': {
      const filters = list([
        args.query,
        args.cuisine,
        args.veg && 'veg',
        args.min_spice && 'spicy',
        args.max_price && `under ₹${args.max_price}`,
        args.max_eta && `within ${args.max_eta} min`,
        args.min_rating && `rated ${args.min_rating}+`,
        args.exclude_allergens?.length && `no ${args.exclude_allergens.map(allergenName).join(' or ')}`,
      ])
      const found = result?.total_found
      return `Searched restaurants${filters && `: ${filters}`}${found === undefined ? '' : ` (${found} found)`}`
    }
    case 'get_menu':
      return `Read the menu${result?.restaurant ? ` at ${result.restaurant.name}` : ''}`
    case 'add_to_cart':
      return args.qty === 0 ? 'Removed a dish from the cart' : 'Updated the cart'
    case 'view_cart':
      return 'Checked the cart'
    case 'preview_order':
      return 'Prepared the order for you to check'
    case 'track_order':
      return 'Checked the order'
    case 'cancel_order':
      return 'Asked you about cancelling'
    default:
      return name.replaceAll('_', ' ')
  }
}

function Tools({ tools }) {
  return (
    <ul className="tools">
      {tools.map((tool, index) => (
        <li key={index} className={tool.ok === undefined ? 'running' : tool.ok ? 'ok' : 'refused'}>
          <details>
            <summary>
              {describe(tool)}
              {tool.ok === false && <em> not allowed</em>}
            </summary>
            <pre>{JSON.stringify({ tool: tool.name, sent: tool.arguments, got: tool.result }, null, 2)}</pre>
          </details>
        </li>
      ))}
    </ul>
  )
}

// Memoised, because typing and streaming redraw the page many times a second and old messages never change.
const Bubble = memo(function Bubble({ message }) {
  if (message.from === 'you') return <p className="bubble you">{message.text}</p>
  return (
    <>
      {message.tools.length > 0 && <Tools tools={message.tools} />}
      {message.text && <p className="bubble">{message.text}</p>}
      {message.live && !message.text && (
        <p className="bubble typing" aria-label="Genie is thinking">
          <i />
          <i />
          <i />
        </p>
      )}
      {message.error && <p className="bubble failed">{message.error}</p>}
    </>
  )
})

const YES = { order: 'Yes, pay on delivery', large_order: "Yes, I'm sure", cancel: 'Yes, cancel it' }

export default function Messages({ messages, loaded, approval, onSay, onChange }) {
  const box = useRef(null)
  const pinned = useRef(true)
  useEffect(() => {
    if (pinned.current) box.current.scrollTop = box.current.scrollHeight
  }, [messages, approval])

  return (
    <div
      className="messages"
      ref={box}
      onScroll={({ currentTarget: el }) => {
        pinned.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80
      }}
    >
      {loaded && !messages.length && (
        <div className="empty">
          <h1>What are you hungry for?</h1>
          <p>Say it however you like, in English or Hinglish. Include a price, a time or anything to avoid.</p>
          <div className="starters">
            {STARTERS.map((text) => (
              <button key={text} className="quiet" onClick={() => onSay(text)}>
                {text}
              </button>
            ))}
          </div>
        </div>
      )}
      <div role="log" aria-label="Conversation">
        {messages.map((message) =>
          message.from === 'you' ? (
            <Bubble key={message.id} message={message} />
          ) : (
            <div key={message.id} className="genie" aria-busy={Boolean(message.live)}>
              <Bubble message={message} />
              {approval?.id === message.id && (
                <div className="actions">
                  <button className="primary" onClick={() => onSay('yes')}>
                    {YES[approval.kind]}
                  </button>
                  {approval.kind !== 'cancel' && (
                    <a className="quiet" href="#/cart">
                      Go to cart to pay online
                    </a>
                  )}
                  <button className="quiet" onClick={() => (approval.kind === 'order' ? onChange() : onSay('no'))}>
                    {approval.kind === 'order' ? 'Change something' : 'No'}
                  </button>
                </div>
              )}
            </div>
          ),
        )}
      </div>
    </div>
  )
}
