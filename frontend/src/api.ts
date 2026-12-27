/** Shapes match twiggy/commerce/service.py. */
export type VegType = 'veg' | 'egg' | 'nonveg'
export type Status = 'PLACED' | 'ACCEPTED' | 'PREPARING' | 'OUT_FOR_DELIVERY' | 'DELIVERED' | 'CANCELLED'

export interface Line {
  dish_id: string
  name: string
  veg_type: VegType | null
  quantity: number
  price: number
  line_total: number
  for_person?: string | null
}

export interface Address {
  label: string
  line: string
  city: string
}

export interface Cart {
  restaurant_name: string | null
  items: Line[]
  total: number
  eta_minutes: number | null
  safety_checks: string[]
  warnings: string[]
}

export interface Order {
  order_id: string
  status: Status
  restaurant_name: string
  items: Line[]
  total: number
  deliver_to: Address
  placed_at: string
  eta_minutes: number
  cancel_seconds_left: number
}

export interface Preview {
  confirmation_id: string
  cart: Cart
  deliver_to: Address
}

export interface Me {
  name: string
  email: string
  diet: string
  budget: number | null
  allergens: string[]
  address: Address & { lat: number; lng: number }
}

export interface Options {
  cities: Record<string, string[]>
  diets: string[]
  allergens: string[]
}

export type Entry =
  | { id: number | string; kind: 'user' | 'genie'; text: string; streaming?: boolean }
  | { id: string; kind: 'call'; name: string; label: string; arguments: Record<string, unknown> }
  | { id: string; kind: 'result'; name: string; ok: boolean; text: string; card: Preview | Order | null }
  | { id: string; kind: 'notice'; text: string }

export interface Chat {
  chat_id: string
  ready: boolean
  entries: Entry[]
}

export type GenieEvent =
  | { type: 'text'; text: string }
  | { type: 'text_end' }
  | { type: 'tool_start'; id: string; name: string; label: string; arguments: Record<string, unknown> }
  | { type: 'tool_end'; id: string; name: string; ok: boolean; text: string; card: Preview | Order | null }
  | { type: 'done'; tool_calls: number; cost: number; seconds: number }
  | { type: 'error'; text: string }

export class ApiError extends Error {
  status: number
  constructor(status: number, message: string) {
    super(message)
    this.status = status
  }
}

async function request(method: string, path: string, body?: unknown, headers: Record<string, string> = {}): Promise<Response> {
  const response = await fetch(`/api${path}`, {
    method,
    headers: body === undefined ? headers : { ...headers, 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })
  if (!response.ok) {
    const { detail } = await response.json().catch(() => ({ detail: null }))
    const message = Array.isArray(detail) ? `Check this field: ${detail[0]?.loc?.at(-1)}. ${detail[0]?.msg}.` : detail
    throw new ApiError(response.status, message ?? 'Twiggy could not be reached. Try again in a moment.')
  }
  return response
}

export async function api<T>(method: string, path: string, body?: unknown, headers?: Record<string, string>): Promise<T> {
  const response = await request(method, path, body, headers)
  return response.status === 204 ? (undefined as T) : response.json()
}

/** Sends a message and reads Genie's answer as it is written. */
export async function sendMessage(chatId: string, text: string, onEvent: (event: GenieEvent) => void): Promise<void> {
  const response = await request('POST', `/genie/chat/${chatId}/messages`, { text })
  if (response.status === 202 || !response.body) return // Genie was already working and will include this message
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader()
  let waiting = ''
  for (;;) {
    const { done, value } = await reader.read()
    if (done) return
    waiting += value
    const events = waiting.split('\n\n')
    waiting = events.pop()!
    for (const event of events) if (event.startsWith('data: ')) onEvent(JSON.parse(event.slice(6)))
  }
}
