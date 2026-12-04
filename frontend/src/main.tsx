import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'
import Received from './Received.tsx'

// ?received=<thread_id> 이면 감염내과의 '받은 의뢰서' 화면, 아니면 의뢰의의 협진 요청 화면
const received = new URLSearchParams(window.location.search).get('received')

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    {received ? <Received threadId={received} /> : <App />}
  </StrictMode>,
)
