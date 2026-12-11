import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv } from 'vite'

export default defineConfig(({ mode }) => {
  const environment = loadEnv(mode, '.', '')
  const apiBaseUrl = environment.VITE_API_BASE_URL?.trim()

  if (mode === 'production' && !apiBaseUrl) {
    throw new Error(
      'Missing VITE_API_BASE_URL. Set it to the deployed HTTPS backend URL before building the frontend.',
    )
  }

  if (mode === 'production') {
    let parsedApiUrl
    try {
      parsedApiUrl = new URL(apiBaseUrl)
    } catch {
      throw new Error('VITE_API_BASE_URL must be an absolute HTTPS URL.')
    }

    if (
      parsedApiUrl.protocol !== 'https:' ||
      parsedApiUrl.username ||
      parsedApiUrl.password ||
      parsedApiUrl.search ||
      parsedApiUrl.hash
    ) {
      throw new Error(
        'VITE_API_BASE_URL must be an HTTPS URL without embedded credentials, query parameters, or fragments.',
      )
    }
  }

  return {
    plugins: [react()],
  }
})
