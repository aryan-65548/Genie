import { useEffect, useRef, useState } from 'react'
import Icon from './Icon.jsx'
import Plate from './Plate.jsx'

export function Header({ page, query, profile, count, onSearch, onEditProfile, onConnect, onSignOut }) {
  const [text, setText] = useState(query)
  const menu = useRef(null)
  useEffect(() => setText(query), [query])
  useEffect(() => {
    const close = (event) => {
      if (event.type === 'keydown' ? event.key === 'Escape' : !menu.current?.contains(event.target))
        menu.current?.removeAttribute('open')
    }
    document.addEventListener('pointerdown', close)
    document.addEventListener('keydown', close)
    return () => {
      document.removeEventListener('pointerdown', close)
      document.removeEventListener('keydown', close)
    }
  }, [])
  const current = (name) => (page === name ? 'page' : undefined)
  const pick = (action) => () => {
    menu.current.removeAttribute('open')
    action?.()
  }

  return (
    <header className="top">
      <a className="logo" href="#/" aria-label="Twiggy Genie, home">
        <Plate />
        <span className="brand">Twiggy Genie</span>
      </a>
      <button className="place" onClick={onEditProfile}>
        <Icon name="pin" />
        <span>
          <strong>{profile.city}</strong>
          <small>{profile.address_line || 'Add your address'}</small>
        </span>
      </button>
      <form
        className="find"
        role="search"
        onSubmit={(event) => {
          event.preventDefault()
          event.currentTarget.querySelector('input').blur()
          onSearch(text.trim())
        }}
      >
        <Icon name="search" />
        <input
          type="search"
          aria-label="Search for a dish or restaurant"
          placeholder="Search for a dish or restaurant"
          maxLength={100}
          enterKeyHint="search"
          value={text}
          onChange={(event) => setText(event.target.value)}
        />
      </form>
      <nav className="links" aria-label="Main">
        <a href="#/chat" aria-current={current('chat')}>
          <Icon name="genie" />
          Ask Genie
        </a>
        <a href="#/orders" aria-current={current('orders')}>
          <Icon name="orders" />
          Orders
        </a>
        <a className="cart-link" href="#/cart" aria-current={current('cart')}>
          <Icon name="cart" />
          Cart
          {count > 0 && <b className="badge">{count}</b>}
        </a>
      </nav>
      <button className="connect-button" onClick={onConnect}>
        Connect Claude
      </button>
      <details className="account" ref={menu}>
        <summary aria-label="Your account">
          {profile.name ? <b aria-hidden="true">{[...profile.name][0].toUpperCase()}</b> : <Icon name="user" />}
        </summary>
        <div>
          {profile.name && <p>{profile.name}</p>}
          <button onClick={pick(onEditProfile)}>Your profile</button>
          <a href="#/history" onClick={pick()}>
            Past chats
          </a>
          <button onClick={pick(onSignOut)}>Sign out</button>
        </div>
      </details>
    </header>
  )
}

export function Tabs({ page, count }) {
  const tabs = [
    ['home', '', 'Home', 'home'],
    ['chat', 'chat', 'Genie', 'genie'],
    ['cart', 'cart', 'Cart', 'cart'],
    ['orders', 'orders', 'Orders', 'orders'],
  ]
  return (
    <nav className="tabs" aria-label="Main">
      {tabs.map(([name, path, label, icon]) => (
        <a key={name} href={`#/${path}`} aria-current={page === name ? 'page' : undefined}>
          <Icon name={icon} />
          {label}
          {name === 'cart' && count > 0 && <b className="badge">{count}</b>}
        </a>
      ))}
    </nav>
  )
}
