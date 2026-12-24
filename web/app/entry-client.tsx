import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { RouterProvider } from 'react-router'
import { trackChunkLoadErrors } from './chunk-load-error'
import { readOAuthRegistrationSignal } from './oauth-registration-signal'
import { createAppRouter } from './router'
import '@/instrumentation-client'

const rootElement = document.getElementById('root')
if (!rootElement) throw new Error('Missing #root element in index.html')

trackChunkLoadErrors()
readOAuthRegistrationSignal()

const router = createAppRouter()

createRoot(rootElement).render(
  <StrictMode>
    <RouterProvider router={router} />
  </StrictMode>,
)
