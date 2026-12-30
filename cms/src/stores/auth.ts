import { computed, ref } from 'vue'
import { defineStore } from 'pinia'

import { fetchMe, login as apiLogin, logout as apiLogout } from '@/api/auth'
import { ApiError, clearToken, getToken, setToken } from '@/api/http'
import type { User } from '@/api/types'

/**
 * Authentication state: JWT + logged-in user.
 * The token lives in localStorage so the session survives a reload.
 */
export const useAuthStore = defineStore('auth', () => {
  const token = ref<string | null>(getToken())
  const user = ref<User | null>(null)

  const isLoggedIn = computed(() => token.value !== null)
  const isAdmin = computed(() => user.value?.role === 'admin')

  async function login(email: string, password: string): Promise<void> {
    const accessToken = await apiLogin(email, password)
    setToken(accessToken)
    token.value = accessToken
    try {
      user.value = await fetchMe()
    } catch (error) {
      // Do not leave a half-established session behind.
      logout()
      throw error
    }
  }

  let pendingUserLoad: Promise<void> | null = null

  /** Load user data after a reload with an existing token. */
  async function ensureUserLoaded(): Promise<void> {
    if (!token.value || user.value) return
    if (pendingUserLoad) return pendingUserLoad
    pendingUserLoad = (async () => {
      try {
        user.value = await fetchMe()
      } catch (error) {
        // Only an invalid/forbidden session ends the login; transient failures keep the token.
        if (error instanceof ApiError && (error.status === 401 || error.status === 403)) {
          logout()
        }
      } finally {
        pendingUserLoad = null
      }
    })()
    return pendingUserLoad
  }

  /** Refresh the current user (e.g. after editing the own account). */
  async function refreshUser(): Promise<void> {
    if (!token.value) return
    try {
      user.value = await fetchMe()
    } catch (error) {
      if (error instanceof ApiError && (error.status === 401 || error.status === 403)) {
        logout()
      }
    }
  }

  function logout(): void {
    // Local session ends immediately; the server-side token revocation runs
    // in the background (best effort, does not block navigation). After a
    // 401 the token is already gone locally, so no request is sent.
    if (getToken()) {
      void apiLogout()
    }
    clearToken()
    token.value = null
    user.value = null
  }

  return { token, user, isLoggedIn, isAdmin, login, ensureUserLoaded, refreshUser, logout }
})
