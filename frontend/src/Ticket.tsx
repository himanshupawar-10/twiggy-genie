import type { Cart, VegType } from './api'
import { lineKey } from './ticketLines'

/** The square mark printed on every food packet in India. */
export function VegMark({ type }: { type: VegType | null }) {
  if (!type) return null
  return <span className={`mark ${type}`} role="img" aria-label={{ veg: 'Veg', egg: 'Contains egg', nonveg: 'Non-veg' }[type]} />
}

/** The cart, drawn as the carbon copy a kitchen gets. Buttons appear only when it can be changed. */
export default function Ticket({ cart, onQuantity }: {
  cart: Cart
  onQuantity?: (line: string, quantity: number) => void
}) {
  if (!cart.items.length) {
    return (
      <div className="ticket blank">
        <p>Nothing on the ticket yet. Dishes appear here as Genie adds them.</p>
      </div>
    )
  }
  return (
    <div className="ticket">
      <h3>{cart.restaurant_name}</h3>
      <ul className="lines">
        {cart.items.map((item) => (
          <li key={lineKey(item)}>
            <VegMark type={item.veg_type} />
            <span className="dish">{item.name}{item.for_person && <small>for {item.for_person}</small>}</span>
            {onQuantity ? (
              <span className="stepper">
                <button aria-label={`One less ${item.name}${item.for_person ? ` for ${item.for_person}` : ''}`} onClick={() => onQuantity(lineKey(item), item.quantity - 1)}>−</button>
                <span>{item.quantity}</span>
                <button aria-label={`One more ${item.name}${item.for_person ? ` for ${item.for_person}` : ''}`} onClick={() => onQuantity(lineKey(item), item.quantity + 1)}>+</button>
              </span>
            ) : <span className="times">× {item.quantity}</span>}
            <span className="amount">₹{item.line_total}</span>
          </li>
        ))}
      </ul>
      <p className="total"><span>Total</span><span>₹{cart.total}</span></p>
      <p className="eta">Reaches you in about {cart.eta_minutes} minutes</p>
      {cart.safety_checks.length > 0 && (
        <ul className="checks" aria-label="Safety checks">
          {cart.safety_checks.map((check) => <li key={check}>{check}</li>)}
        </ul>
      )}
      {cart.warnings.length > 0 && (
        <ul className="warnings" aria-label="Please note">
          {cart.warnings.map((warning) => <li key={warning}>{warning.replace(' Tell the user before they confirm.', '')}</li>)}
        </ul>
      )}
    </div>
  )
}
