import { useEffect, useRef } from 'react'

export default function Question({ text, yes, no, onAnswer }) {
  const dialog = useRef(null)
  useEffect(() => dialog.current.showModal(), [])
  return (
    <dialog ref={dialog} onClose={() => onAnswer(dialog.current.returnValue === 'yes')}>
      <form method="dialog">
        <p>{text}</p>
        <div className="actions">
          <button className="primary" value="yes">
            {yes}
          </button>
          <button className="quiet" value="no">
            {no}
          </button>
        </div>
      </form>
    </dialog>
  )
}
