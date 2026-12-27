import { useEffect, useState } from 'react'
import { api, type Order } from './api'
import OrderCard from './OrderCard'

export default function OrdersPage({ onAgain }: { onAgain: () => void }) {
  const [orders, setOrders] = useState<Order[]>()
  const [problem, setProblem] = useState('')

  useEffect(() => {
    api<{ orders: Order[] }>('GET', '/orders').then((found) => setOrders(found.orders), (error: Error) => setProblem(error.message))
  }, [])

  if (!orders) return <p className="alone">{problem || 'Opening your orders'}</p>
  return (
    <main className="profile">
      <h1>Your orders</h1>
      {!orders.length && <p>No orders yet. Tell Genie what you feel like eating and your first one will show up here.</p>}
      {orders.map((order) => (
        <section className="card" key={order.order_id}>
          <p className="hint">{new Date(order.placed_at).toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' })}</p>
          <OrderCard order={order} onAgain={onAgain}
            onChange={(changed) => setOrders(orders.map((o) => (o.order_id === changed.order_id ? changed : o)))} />
        </section>
      ))}
    </main>
  )
}
