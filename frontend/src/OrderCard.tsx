import { useEffect, useState } from 'react'
import { api, type Order, type Status } from './api'
import { Button } from './Button'

const STAGES: [Status, string][] = [
  ['PLACED', 'Placed'],
  ['ACCEPTED', 'Accepted'],
  ['PREPARING', 'Cooking'],
  ['OUT_FOR_DELIVERY', 'On the way'],
  ['DELIVERED', 'Delivered'],
]

export default function OrderCard({ order, onChange, onAgain }: {
  order: Order
  onChange: (order: Order) => void
  onAgain: () => void
}) {
  const [left, setLeft] = useState(order.cancel_seconds_left)
  const [problem, setProblem] = useState('')

  useEffect(() => {
    const until = Date.now() + order.cancel_seconds_left * 1000
    const tick = () => setLeft(Math.max(0, Math.ceil((until - Date.now()) / 1000)))
    tick()
    const timer = setInterval(tick, 500)
    return () => clearInterval(timer)
  }, [order])

  async function cancel() {
    try {
      onChange(await api<Order>('POST', `/orders/${order.order_id}/cancel`))
    } catch (error) {
      setProblem((error as Error).message)
    }
  }

  async function again() {
    try {
      await api('POST', `/orders/${order.order_id}/again`)
      onAgain()
    } catch (error) {
      setProblem((error as Error).message)
    }
  }

  const reached = STAGES.findIndex(([status]) => status === order.status)
  return (
    <div className="order">
      <p className="order-title">
        {order.items.map((i) => `${i.quantity} × ${i.name}`).join(', ')} from {order.restaurant_name}, ₹{order.total}
      </p>
      {order.status === 'CANCELLED' ? <p className="cancelled">Cancelled. You will not be charged.</p> : (
        <ol className="stages">
          {STAGES.map(([status, label], index) => (
            <li key={status} className={index < reached ? 'past' : index === reached ? 'now' : ''}
              aria-current={index === reached ? 'step' : undefined}>{label}</li>
          ))}
        </ol>
      )}
      <div className="order-foot">
        <span>{order.order_id}</span>
        {left > 0 && order.status !== 'CANCELLED' && (
          <Button className="undo" onPress={cancel}>Cancel order ({left}s left)</Button>
        )}
        {(order.status === 'DELIVERED' || order.status === 'CANCELLED') && (
          <Button className="secondary" onPress={again}>Order again</Button>
        )}
      </div>
      {problem && <p className="problem" role="alert">{problem}</p>}
    </div>
  )
}
