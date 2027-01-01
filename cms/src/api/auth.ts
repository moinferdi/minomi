import { apiFetch } from './http'
import type { User } from './types'

export function login(email: string, password: string): Promise<string> {
  return apiFetch<{ access_token: string; token_type: string }>('/auth/login', {
    method: 'POST',
    form: { username: email, password },
  }).then((response) => response.access_token)
}

export async function logout(): Promise<void> {
  // Best effort: tell the backend to invalidate all tokens of this user.
  // Even if the request fails, the local session is cleared.
  try {
    await apiFetch('/auth/logout', { method: 'POST', skipAuthExpired: true })
  } catch {
    // ignore network/expired-session errors – local logout still happens
  }
}

export function fetchMe(): Promise<User> {
  return apiFetch<User>('/auth/me')
}
