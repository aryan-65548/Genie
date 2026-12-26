import { useState } from 'react'
import { api } from './api.js'
import Plate from './Plate.jsx'
import ProfileFields, { NameField, NEW_PROFILE } from './ProfileFields.jsx'

export default function Auth({ onSignedIn, notice, connecting }) {
  const [mode, setMode] = useState('login')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [profile, setProfile] = useState(NEW_PROFILE)
  const [error, setError] = useState(notice)
  const [busy, setBusy] = useState(false)
  const [shy, setShy] = useState(false)
  const joining = mode === 'signup'

  const submit = async (event) => {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      const body = joining ? { email, password, ...profile } : { email, password }
      onSignedIn(await api(`/auth/${mode}`, 'POST', body))
    } catch (problem) {
      setError(problem.message)
      setBusy(false)
    }
  }

  return (
    <main className="auth">
      <aside className="leaf">
        <p className="brand">Twiggy Genie</p>
        <Plate mood={shy ? 'shy' : 'idle'} />
        <p className="leaf-line">Tell me what you're craving. I'll find it, and I'll always ask before I order.</p>
      </aside>
      <section className="auth-side">
        <form className="auth-form" onSubmit={submit}>
          <h1>{joining ? 'Create your account' : 'Welcome back'}</h1>
          {connecting && <p>{joining ? 'Create an account' : 'Sign in'} to connect your assistant to Twiggy.</p>}
          {joining && <NameField value={profile.name} onChange={(name) => setProfile({ ...profile, name })} />}
          <label className="field">
            Email
            <input
              type="email"
              required
              autoComplete="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </label>
          <label className="field">
            Password
            <input
              type="password"
              required
              minLength={joining ? 10 : undefined}
              maxLength={200}
              autoComplete={joining ? 'new-password' : 'current-password'}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              onFocus={() => setShy(true)}
              onBlur={() => setShy(false)}
            />
            {joining && <small>At least 10 characters</small>}
          </label>
          {joining && <ProfileFields value={profile} onChange={setProfile} />}
          <div role="alert" className="error">
            {error}
          </div>
          <button className="primary" disabled={busy}>
            {busy ? 'One moment…' : joining ? 'Create account' : 'Sign in'}
          </button>
          <p className="auth-links">
            {joining ? 'Already have an account?' : 'New here?'}{' '}
            <button
              type="button"
              className="link"
              onClick={() => {
                setMode(joining ? 'login' : 'signup')
                setError('')
              }}
            >
              {joining ? 'Sign in' : 'Create an account'}
            </button>
          </p>
        </form>
      </section>
    </main>
  )
}
