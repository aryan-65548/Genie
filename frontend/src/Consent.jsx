import { useEffect, useState } from 'react'
import { api } from './api.js'
import Plate from './Plate.jsx'

const PREFIX = '#/connect/'
/** The request an assistant sent the browser here with, if there is one. */
export const pendingRequest = () =>
  window.location.hash.startsWith(PREFIX) ? window.location.hash.slice(PREFIX.length) : null

/** Asks the signed-in user whether an assistant may order for them. */
export default function Consent({ request, onSwitchAccount }) {
  const [details, setDetails] = useState(null)
  const [error, setError] = useState('')
  const [step, setStep] = useState('asking')

  useEffect(() => {
    api('/api/connections/request', 'POST', { request }).then(setDetails, (problem) => setError(problem.message))
  }, [request])

  const decide = async (allow) => {
    setStep('sending')
    setError('')
    try {
      const { redirect_to: back } = await api('/api/connections/decision', 'POST', { request, allow })
      setStep('done')
      window.location.assign(back)
    } catch (problem) {
      setError(problem.message)
      setStep('asking')
    }
  }

  return (
    <main className="consent">
      <Plate mood={step === 'done' ? 'happy' : 'idle'} />
      {step === 'done' ? (
        <p>Taking you back to {details.app}. You can close this page if it stays open.</p>
      ) : details ? (
        <>
          <h1>Let {details.app} use your Twiggy account?</h1>
          <p>It will be able to:</p>
          <ul>
            <li>See your city, diet, allergies and past orders</li>
            <li>Search menus and change your cart</li>
            <li>Place, track and cancel orders for you</li>
          </ul>
          <p>Dishes that break your diet or allergies stay blocked. You can disconnect it at any time.</p>
          <p>
            You will go back to <strong>{details.returns_to}</strong>. Only allow this if you were just connecting from
            there.
          </p>
          <div className="actions">
            <button className="primary" onClick={() => decide(true)} disabled={step === 'sending'}>
              {step === 'sending' ? 'One moment…' : 'Allow'}
            </button>
            <button className="quiet" onClick={() => decide(false)} disabled={step === 'sending'}>
              Don't allow
            </button>
          </div>
          <button className="link" onClick={onSwitchAccount} disabled={step === 'sending'}>
            Use a different account
          </button>
        </>
      ) : (
        !error && <p>One moment…</p>
      )}
      <div role="alert" className="error">
        {error}
      </div>
      {error && !details && (
        <a className="primary" href="./">
          Go to Twiggy Genie
        </a>
      )}
    </main>
  )
}
