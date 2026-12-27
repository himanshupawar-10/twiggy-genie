import type { Status } from './api'

/** What the chat says when an order moves on, after the restaurant's name. */
export const NEWS: Partial<Record<Status, string>> = {
  ACCEPTED: 'accepted your order',
  PREPARING: 'started cooking',
  OUT_FOR_DELIVERY: 'sent your food out for delivery',
  DELIVERED: 'delivered your food. Enjoy!',
}
