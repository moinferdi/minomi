import { apiFetch } from './http'
import type { User, UserCreatePayload, UserPayload } from './types'

export function listUsers(): Promise<User[]> {
  return apiFetch<User[]>('/users', { params: { limit: 100 } })
}

export function createUser(payload: UserCreatePayload): Promise<User> {
  return apiFetch<User>('/users', { method: 'POST', body: payload })
}

export function updateUser(id: number, payload: Partial<UserPayload>): Promise<User> {
  return apiFetch<User>(`/users/${id}`, { method: 'PATCH', body: payload })
}

export function deleteUser(id: number): Promise<void> {
  return apiFetch<void>(`/users/${id}`, { method: 'DELETE' })
}
