import { useCallback, useEffect, useState } from 'react'
import { api, ApiError, type Me } from './api'
import ChatPage from './ChatPage'
import ConnectPage from './ConnectPage'
import { ORDER_AGAIN } from './Conversation'
import GroupPage from './GroupPage'
import OrdersPage from './OrdersPage'
import ProfilePage from './ProfilePage'
import Welcome from './Welcome'

export default function App() {
  const [, page, id] = location.pathname.match(/^\/(group|connect)\/([\w-]+)$/) ?? []
  return page === 'group' ? <GroupPage code={id} /> : <Signed connect={id} />
}

/** `connect` is the request of an AI app that wants to order for whoever is signed in. */
function Signed({ connect }: { connect?: string }) {
  const [me, setMe] = useState<Me | null>()
  const [page, setPage] = useState<'chat' | 'orders' | 'profile'>('chat')
  const [opening, setOpening] = useState<string>()
  const [problem, setProblem] = useState('')

  const loadMe = useCallback(async () => {
    try {
      setMe(await api<Me>('GET', '/me'))
    } catch (error) {
      if (error instanceof ApiError && error.status === 401) setMe(null)
      else setProblem('Twiggy could not be reached. Refresh the page to try again.')
    }
  }, [])

  useEffect(() => void loadMe(), [loadMe])

  if (problem) return <p className="alone">{problem}</p>
  if (me === undefined) return <p className="alone">Opening Twiggy</p>
  if (me === null) return <Welcome onSignedIn={loadMe} connecting={!!connect} />
  if (connect) return <ConnectPage me={me} request={connect} />

  async function logOut() {
    await api('POST', '/logout')
    setPage('chat')
    setMe(null)
  }

  return (
    <div className="shell">
      <header className="bar">
        <strong className="wordmark">Twiggy Genie</strong>
        <nav>
          <button className="tab" aria-current={page === 'chat'} onClick={() => setPage('chat')}>Genie</button>
          <button className="tab" aria-current={page === 'orders'} onClick={() => setPage('orders')}>Orders</button>
          <button className="tab" aria-current={page === 'profile'} onClick={() => setPage('profile')}>Profile</button>
          <button className="tab" onClick={logOut}>Log out</button>
        </nav>
      </header>
      {page === 'chat' && <ChatPage me={me} opening={opening} onOpened={() => setOpening(undefined)} />}
      {page === 'orders' && <OrdersPage onAgain={() => { setOpening(ORDER_AGAIN); setPage('chat') }} />}
      {page === 'profile' && <ProfilePage me={me} onSaved={loadMe} />}
    </div>
  )
}
