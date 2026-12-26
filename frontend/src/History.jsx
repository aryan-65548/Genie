import { useEffect, useState } from 'react'
import { api } from './api.js'
import { day } from './format.js'

export default function History({ current, busy, onOpen, onNew, onDeleted }) {
  const [chats, setChats] = useState(null)
  const [asking, setAsking] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => {
    api('/api/chats').then(setChats, (problem) => setError(problem.message))
  }, [])

  const remove = async (id) => {
    try {
      await api(`/api/chats/${id}`, 'DELETE')
      setChats((all) => all.filter((chat) => chat.id !== id))
      onDeleted(id)
      setError('')
    } catch (problem) {
      setError(problem.message)
    }
    setAsking(null)
  }

  return (
    <div className="page">
      <div className="page-head">
        <h1>Your chats</h1>
        <button className="primary" onClick={onNew} disabled={busy}>
          New chat
        </button>
      </div>
      <div role="alert" className="error">
        {error}
      </div>
      {!chats && !error && <p>Loading your chats…</p>}
      {chats?.length === 0 && <p>No chats yet. Everything you ask Genie is saved here.</p>}
      <ul className="rows">
        {chats?.map((chat) => (
          <li key={chat.id} className="chat-row">
            <button className="open" onClick={() => onOpen(chat.id)} disabled={busy}>
              <strong>{chat.title}</strong>
              <small>
                {day(chat.updated_at)}
                {chat.id === current && ' (open now)'}
              </small>
            </button>
            {asking === chat.id ? (
              <span className="sure">
                <button className="link danger" onClick={() => remove(chat.id)} disabled={busy}>
                  Yes, delete
                </button>
                <button className="link" onClick={() => setAsking(null)}>
                  Keep
                </button>
              </span>
            ) : (
              <button className="link" aria-label={`Delete chat: ${chat.title}`} onClick={() => setAsking(chat.id)}>
                Delete
              </button>
            )}
          </li>
        ))}
      </ul>
    </div>
  )
}
