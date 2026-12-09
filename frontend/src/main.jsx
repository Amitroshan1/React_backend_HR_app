import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import "./index.css"
import {App} from './App.jsx'
import { installSessionFetchGuard } from './utils/sessionTimeout'
import { getAccessToken, hydrateAccessTokenFromCookie, installAccessTokenMemory } from './utils/authSession'

async function boot() {
  installAccessTokenMemory()
  installSessionFetchGuard()

  if ('serviceWorker' in navigator && import.meta.env.PROD) {
    navigator.serviceWorker.register(`${import.meta.env.BASE_URL}sw.js`, {
      updateViaCache: 'none',
    }).catch(() => {})
  }

  if (!getAccessToken() && window.location.pathname !== "/") {
    await hydrateAccessTokenFromCookie()
  }

  createRoot(document.getElementById('root')).render(
    <StrictMode>
      <App />
    </StrictMode>,
  )
}

void boot()
