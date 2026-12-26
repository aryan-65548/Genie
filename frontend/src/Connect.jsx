import { useEffect, useRef, useState } from 'react'
import { api } from './api.js'
import { day } from './format.js'

// In development the API runs on its own port; once built, it serves this page too.
const MCP_URL = `${import.meta.env.DEV ? 'http://localhost:8000' : window.location.origin}/mcp`
const LOCAL = ['localhost', '127.0.0.1'].includes(window.location.hostname)

function Connections() {
  const [list, setList] = useState([])
  const [error, setError] = useState('')
  useEffect(() => {
    api('/api/connections').then(setList, (problem) => setError(problem.message))
  }, [])
  const remove = async (id) => {
    try {
      await api(`/api/connections/${id}`, 'DELETE')
      setList((all) => all.filter((item) => item.id !== id))
    } catch (problem) {
      setError(problem.message)
    }
  }
  return (
    <>
      {list.length > 0 && (
        <section>
          <h3>Connected now</h3>
          <ul className="connections">
            {list.map((item) => (
              <li key={item.id}>
                <span>
                  <strong>{item.app}</strong>
                  <small>{day(item.connected_at)}</small>
                </span>
                <button className="quiet" onClick={() => remove(item.id)} aria-label={`Disconnect ${item.app}`}>
                  Disconnect
                </button>
              </li>
            ))}
          </ul>
        </section>
      )}
      <div role="alert" className="error">
        {error}
      </div>
    </>
  )
}

/** Shows how to order from Claude with this account: one link to paste, then a sign-in page. */
export default function Connect({ onClose }) {
  const dialog = useRef(null)
  const [copied, setCopied] = useState('')
  const [error, setError] = useState('')
  useEffect(() => dialog.current.showModal(), [])

  const copy = async (what, getText) => {
    setError('')
    try {
      await navigator.clipboard.writeText(await getText())
      setCopied(what)
    } catch (problem) {
      setError(problem.status === undefined ? "Couldn't copy. Select the text and copy it yourself." : problem.message)
    }
  }

  return (
    <dialog ref={dialog} onClose={onClose} aria-labelledby="connect-title">
      <div className="connect">
        <h2 id="connect-title">Order from Claude</h2>
        {LOCAL && (
          <p className="warning">
            This is a copy running on your computer. Claude can only use this link once the site is online.
          </p>
        )}
        <ol>
          <li>
            Copy this link.
            <div className="copy">
              <code>{MCP_URL}</code>
              <button className="primary" onClick={() => copy('link', () => MCP_URL)}>
                {copied === 'link' ? 'Copied' : 'Copy link'}
              </button>
            </div>
          </li>
          <li>
            Open{' '}
            <a className="link" href="https://claude.ai/customize/connectors" target="_blank" rel="noreferrer">
              Claude's connectors page
            </a>
            , choose Add, then Add custom connector, and paste the link.
          </li>
          <li>Press Connect, sign in here, and choose Allow.</li>
        </ol>
        <p>Then ask Claude: “Order something spicy under ₹300 from Twiggy.”</p>
        <Connections />
        <details>
          <summary>Using an app that asks for a key?</summary>
          <p>
            Keep the key private: anyone who has it can order as you. It works for 7 days, and signing out turns it off.
          </p>
          <button
            className="quiet"
            onClick={() => copy('key', async () => (await api('/api/mcp/token', 'POST')).token)}
          >
            {copied === 'key' ? 'Key copied' : 'Create and copy a key'}
          </button>
        </details>
        <div role="alert" className="error">
          {error}
        </div>
        <div className="actions">
          <button className="quiet" onClick={() => dialog.current.close()}>
            Close
          </button>
        </div>
      </div>
    </dialog>
  )
}
