import { useCallback, useEffect, useState } from 'react'
import { api, ApiError, type Me } from './api'
import ChatPage from './ChatPage'
import GroupPage from './GroupPage'
import ProfilePage from './ProfilePage'
import Welcome from './Welcome'

export default function App() {
  const group = location.pathname.match(/^\/group\/([\w-]+)$/)
  return group ? <GroupPage code={group[1]} /> : <Signed />
}

function Signed() {
  const [me, setMe] = useState<Me | null>()
  const [page, setPage] = useState<'chat' | 'profile'>('chat')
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
  if (me === null) return <Welcome onSignedIn={loadMe} />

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
          <button className="tab" aria-current={page === 'chat'} onClick={() => setPage('chat')}>Order</button>
          <button className="tab" aria-current={page === 'profile'} onClick={() => setPage('profile')}>Profile</button>
          <button className="tab" onClick={logOut}>Log out</button>
        </nav>
      </header>
      {page === 'chat' ? <ChatPage me={me} /> : <ProfilePage me={me} onSaved={loadMe} />}
    </div>
  )
}
