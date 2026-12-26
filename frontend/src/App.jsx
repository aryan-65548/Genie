import { useEffect, useState } from 'react'
import { api, refresh, setToken, whenSignedOut } from './api.js'
import Auth from './Auth.jsx'
import Home from './Home.jsx'

export default function App() {
  const [state, setState] = useState({ view: 'loading' })

  const load = async () => {
    try {
      if (await refresh()) setState({ view: 'home', profile: await api('/api/profile') })
      else setState({ view: 'auth' })
    } catch (problem) {
      setState({ view: 'offline', notice: problem.message })
    }
  }

  useEffect(() => {
    whenSignedOut(() => setState({ view: 'auth', notice: 'You were signed out. Please sign in again.' }))
    load()
  }, [])

  const signOut = async () => {
    await api('/auth/logout', 'POST')
    setToken(null)
    setState({ view: 'auth' })
  }

  if (state.view === 'loading') return <p className="splash">Setting the table…</p>
  if (state.view === 'offline')
    return (
      <div className="splash">
        <p>{state.notice}</p>
        <button className="primary" onClick={() => {
            setState({ view: 'loading' })
            load()
          }}>
          Try again
        </button>
      </div>
    )
  if (state.view === 'auth')
    return (
      <Auth
        notice={state.notice ?? ''}
        onSignedIn={({ token, profile }) => {
          setToken(token)
          setState({ view: 'home', profile })
        }}
      />
    )
  return (
    <Home profile={state.profile} onProfile={(profile) => setState({ view: 'home', profile })} onSignOut={signOut} />
  )
}
