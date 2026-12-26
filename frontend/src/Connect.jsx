import { useEffect, useRef, useState } from 'react'
import { api } from './api.js'

// In development the API runs on its own port; once built, it serves this page too.
const MCP_URL = `${import.meta.env.DEV ? 'http://localhost:8000' : window.location.origin}/mcp`

const setup = (key) =>
  JSON.stringify(
    {
      mcpServers: {
        twiggy: {
          command: 'npx',
          args: ['-y', 'mcp-remote', MCP_URL, '--header', 'Authorization:${TWIGGY_AUTH}'],
          env: { TWIGGY_AUTH: `Bearer ${key}` },
        },
      },
    },
    null,
    2,
  )

/** Gives the signed-in user a key, so an assistant uses their own profile, cart and orders. */
export default function Connect({ onClose }) {
  const dialog = useRef(null)
  const [key, setKey] = useState('')
  const [copied, setCopied] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  useEffect(() => dialog.current.showModal(), [])

  const create = async () => {
    setBusy(true)
    setError('')
    try {
      setKey((await api('/api/mcp/token', 'POST')).token)
    } catch (problem) {
      setError(problem.message)
    }
    setBusy(false)
  }
  const copy = async (what, text) => {
    try {
      await navigator.clipboard.writeText(text)
      setCopied(what)
    } catch {
      setError("Couldn't copy. Select the text and copy it yourself.")
    }
  }

  return (
    <dialog ref={dialog} onClose={onClose} aria-labelledby="connect-title">
      <div className="connect">
        <h2 id="connect-title">Connect Claude</h2>
        <p>Order from Claude Desktop with this account. It will use your address, diet, allergies and cart.</p>
        {key && (
          <>
            <ol>
              <li>In Claude Desktop, open Settings, Developer, Edit Config.</li>
              <li>Add this setup and save the file.</li>
              <li>Quit Claude completely, then open it again.</li>
            </ol>
            <pre>{setup(key)}</pre>
            <p>
              Keep this key private: anyone who has it can order as you. It works for 7 days, and signing out of Twiggy
              Genie turns it off.
            </p>
          </>
        )}
        <div role="alert" className="error">
          {error}
        </div>
        <div className="actions">
          {key ? (
            <>
              <button className="primary" onClick={() => copy('setup', setup(key))}>
                {copied === 'setup' ? 'Setup copied' : 'Copy setup'}
              </button>
              <button className="quiet" onClick={() => copy('key', key)}>
                {copied === 'key' ? 'Key copied' : 'Copy key only'}
              </button>
            </>
          ) : (
            <button className="primary" onClick={create} disabled={busy}>
              {busy ? 'One moment…' : 'Create my key'}
            </button>
          )}
          <button className="quiet" onClick={() => dialog.current.close()}>
            Close
          </button>
        </div>
      </div>
    </dialog>
  )
}
