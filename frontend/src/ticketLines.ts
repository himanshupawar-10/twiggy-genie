import type { Cart, Line } from './api'

/** One line of the ticket: the same dish can be there twice, for two people. */
export const lineKey = (line: Line) => `${line.dish_id}/${line.for_person ?? ''}`

/** The ticket with changes the server is still saving. */
export function withWanted(cart: Cart, wanted: Record<string, number>): Cart {
  if (!Object.keys(wanted).length) return cart
  const items = cart.items
    .map((item) => ({ ...item, quantity: wanted[lineKey(item)] ?? item.quantity }))
    .filter((item) => item.quantity > 0)
    .map((item) => ({ ...item, line_total: item.price * item.quantity }))
  return { ...cart, items, total: items.reduce((sum, item) => sum + item.line_total, 0) }
}
