import { Component } from 'react'

/** Without this, one unexpected error would leave a blank page. */
export default class ErrorBoundary extends Component {
  state = { failed: false }

  static getDerivedStateFromError() {
    return { failed: true }
  }

  render() {
    if (!this.state.failed) return this.props.children
    return (
      <div className="splash">
        <p>Something broke on this page. Your cart and orders are saved.</p>
        <button className="primary" onClick={() => window.location.reload()}>
          Reload
        </button>
      </div>
    )
  }
}
