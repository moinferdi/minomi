import { apiFetch } from './http'
import type { User } from './types'

export function login(email: string, password: string): Promise<string> {
  return apiFetch<{ access_token: string; token_type: string }>('/auth/login', {
    method: 'POST',
    form: { username: email, password },
  }).then((response) => response.access_token)
}

export function fetchMe(): Promise<User> {
  return apiFetch<User>('/auth/me')
}
