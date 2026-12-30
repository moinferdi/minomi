import { createPinia, setActivePinia } from 'pinia'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import * as authApi from '@/api/auth'
import { getToken, setToken } from '@/api/http'
import { useAuthStore } from '@/stores/auth'

const user = {
  id: 1,
  email: 'admin@minomi.example',
  name: 'Admin',
  role: 'admin' as const,
  is_active: true,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
}

describe('auth store', () => {
  beforeEach(() => {
    setActivePinia(createPinia())
  })

  it('starts logged out', () => {
    const store = useAuthStore()
    expect(store.isLoggedIn).toBe(false)
    expect(store.isAdmin).toBe(false)
    expect(store.user).toBeNull()
  })

  it('logs in and stores token + user', async () => {
    vi.spyOn(authApi, 'login').mockResolvedValue('jwt-token')
    vi.spyOn(authApi, 'fetchMe').mockResolvedValue(user)
    const store = useAuthStore()

    await store.login('admin@minomi.example', 'Password123!')

    expect(getToken()).toBe('jwt-token')
    expect(store.isLoggedIn).toBe(true)
    expect(store.isAdmin).toBe(true)
    expect(store.user?.name).toBe('Admin')
  })

  it('exposes editor role as not admin', async () => {
    vi.spyOn(authApi, 'fetchMe').mockResolvedValue({ ...user, role: 'editor' })
    setToken('token')
    const store = useAuthStore()
    await store.ensureUserLoaded()
    expect(store.isLoggedIn).toBe(true)
    expect(store.isAdmin).toBe(false)
  })

  it('loads the user only when a token exists and no user is loaded', async () => {
    const fetchMe = vi.spyOn(authApi, 'fetchMe').mockResolvedValue(user)
    const store = useAuthStore()

    await store.ensureUserLoaded()
    expect(fetchMe).not.toHaveBeenCalled()

    setToken('token')
    const storeWithToken = useAuthStore()
    // The store initialises its token ref once; a fresh store picks up the token.
    setActivePinia(createPinia())
    const freshStore = useAuthStore()
    expect(freshStore.token).toBe('token')
    await freshStore.ensureUserLoaded()
    await freshStore.ensureUserLoaded()
    expect(fetchMe).toHaveBeenCalledTimes(1)
    expect(store.user).toBeNull()
  })

  it('logs out when loading the user fails with 401', async () => {
    const { ApiError } = await import('@/api/http')
    vi.spyOn(authApi, 'fetchMe').mockRejectedValue(new ApiError(401, 'abgelaufen'))
    setToken('invalid')
    const store = useAuthStore()
    await store.ensureUserLoaded()
    expect(store.isLoggedIn).toBe(false)
    expect(getToken()).toBeNull()
  })

  it('keeps the token on transient load errors and dedupes concurrent loads', async () => {
    const { ApiError } = await import('@/api/http')
    const fetchMe = vi
      .spyOn(authApi, 'fetchMe')
      .mockRejectedValueOnce(new ApiError(503, 'Server nicht erreichbar'))
    setToken('valid')
    const store = useAuthStore()
    await store.ensureUserLoaded()
    expect(store.isLoggedIn).toBe(true)
    expect(getToken()).toBe('valid')

    fetchMe.mockResolvedValue(user)
    await Promise.all([store.ensureUserLoaded(), store.ensureUserLoaded()])
    expect(store.user?.name).toBe('Admin')
  })

  it('refreshes the user after self-edit', async () => {
    vi.spyOn(authApi, 'fetchMe').mockResolvedValue({ ...user, name: 'Neu' })
    setToken('valid')
    const store = useAuthStore()
    await store.refreshUser()
    expect(store.user?.name).toBe('Neu')
  })

  it('logs out on 403 when refreshing the user and ignores refresh without token', async () => {
    const { ApiError } = await import('@/api/http')
    const store = useAuthStore()
    await store.refreshUser()
    expect(getToken()).toBeNull()

    setToken('valid')
    vi.spyOn(authApi, 'fetchMe').mockRejectedValueOnce(new ApiError(403, 'deaktiviert'))
    await store.refreshUser()
    expect(store.isLoggedIn).toBe(false)
  })

  it('rolls back the login when fetching the user fails', async () => {
    vi.spyOn(authApi, 'login').mockResolvedValue('jwt')
    vi.spyOn(authApi, 'fetchMe').mockRejectedValue(new Error('kaputt'))
    const store = useAuthStore()
    await expect(store.login('a@b.de', 'Password123!')).rejects.toThrow('kaputt')
    expect(store.isLoggedIn).toBe(false)
    expect(getToken()).toBeNull()
  })

  it('logout clears token and user', async () => {
    const logoutSpy = vi.spyOn(authApi, 'logout').mockResolvedValue()
    vi.spyOn(authApi, 'login').mockResolvedValue('jwt-token')
    vi.spyOn(authApi, 'fetchMe').mockResolvedValue(user)
    const store = useAuthStore()
    await store.login('admin@minomi.example', 'Password123!')
    store.logout()
    expect(store.token).toBeNull()
    expect(store.user).toBeNull()
    expect(getToken()).toBeNull()
    expect(logoutSpy).toHaveBeenCalledTimes(1)
  })

  it('does not call the backend when logging out without a token', () => {
    const logoutSpy = vi.spyOn(authApi, 'logout').mockResolvedValue()
    const store = useAuthStore()
    store.logout()
    expect(logoutSpy).not.toHaveBeenCalled()
  })
})
