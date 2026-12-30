/**
 * Central HTTP layer for the backend API.
 *
 * - Base URL is the relative path `/api/v1` (dev: Vite proxy, production:
 *   nginx proxy in the container – no CORS issues)
 * - JWT is sent automatically as Bearer header
 * - 401 (expired session) -> drop token + dispatch `auth:expired`
 * - Errors are thrown as `ApiError` with a readable German message
 */

const TOKEN_KEY = 'minomi-cms-token'
const BASE_URL = '/api/v1'

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY)
}

export function setToken(token: string): void {
  localStorage.setItem(TOKEN_KEY, token)
}

export function clearToken(): void {
  localStorage.removeItem(TOKEN_KEY)
}

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
    public readonly details?: unknown,
  ) {
    super(message)
    this.name = 'ApiError'
  }
}

export interface RequestOptions {
  method?: string
  /** JSON body (serialized automatically) */
  body?: unknown
  /** Form body (application/x-www-form-urlencoded, for login) */
  form?: Record<string, string>
  /** Multipart body (file upload); the browser sets the Content-Type boundary */
  formData?: FormData
  /** Query parameters; empty values (null/undefined/'') are omitted */
  params?: Record<string, string | number | boolean | undefined | null>
  /** Do not dispatch `auth:expired` on 401 (used for explicit logout) */
  skipAuthExpired?: boolean
}

export async function apiFetch<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { method = 'GET', body, form, formData, params, skipAuthExpired = false } = options

  const url = new URL(BASE_URL + path, window.location.origin)
  if (params) {
    for (const [key, value] of Object.entries(params)) {
      if (value !== undefined && value !== null && value !== '') {
        url.searchParams.set(key, String(value))
      }
    }
  }

  const headers: Record<string, string> = {}
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  if (body !== undefined) headers['Content-Type'] = 'application/json'
  if (form !== undefined) headers['Content-Type'] = 'application/x-www-form-urlencoded'

  let requestBody: BodyInit | undefined
  if (formData !== undefined) {
    requestBody = formData
  } else if (body !== undefined) {
    requestBody = JSON.stringify(body)
  } else if (form !== undefined) {
    requestBody = new URLSearchParams(form).toString()
  }

  let response: Response
  try {
    response = await fetch(url, { method, headers, body: requestBody })
  } catch {
    throw new ApiError(
      0,
      'Server nicht erreichbar. Prüfe die Verbindung und versuche es erneut.',
    )
  }

  // Expired/invalid session: drop the token and inform the app.
  if (response.status === 401 && !path.startsWith('/auth/login')) {
    clearToken()
    if (!skipAuthExpired) {
      window.dispatchEvent(new CustomEvent('auth:expired'))
    }
    throw new ApiError(401, 'Sitzung abgelaufen. Bitte erneut anmelden.')
  }

  if (!response.ok) {
    let message = `Serverfehler (HTTP ${response.status})`
    let details: unknown
    try {
      const data = (await response.json()) as { detail?: unknown }
      details = data?.detail
      message = extractErrorMessage(data)
    } catch {
      // response contained no JSON -> keep the default message
    }
    throw new ApiError(response.status, message, details)
  }

  if (response.status === 204) {
    return undefined as T
  }
  return (await response.json()) as T
}

/** Convert FastAPI error formats into a readable message. */
export function extractErrorMessage(data: unknown): string {
  const detail = (data as { detail?: unknown })?.detail

  if (typeof detail === 'string') return detail

  // Validation errors (422): list with loc/msg per field
  if (Array.isArray(detail)) {
    return detail
      .map((entry) => {
        const e = entry as { msg?: string; loc?: (string | number)[] }
        const field = e.loc
          ?.filter((part) => part !== 'body' && part !== 'query' && part !== 'path')
          .join('.')
        return field ? `${field}: ${e.msg ?? 'Ungültige Eingabe'}` : (e.msg ?? 'Ungültige Eingabe')
      })
      .join(' · ')
  }

  return 'Ein unerwarteter Fehler ist aufgetreten.'
}
