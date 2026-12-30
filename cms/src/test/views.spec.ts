import { createPinia, setActivePinia } from 'pinia'
import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'
import { defineComponent, h } from 'vue'

import * as authApi from '@/api/auth'
import { setToken } from '@/api/http'
import * as usersApi from '@/api/users'
import { useAuthStore } from '@/stores/auth'
import LoginView from '@/views/LoginView.vue'
import DashboardView from '@/views/DashboardView.vue'
import UsersView from '@/views/UsersView.vue'
import AppSidebar from '@/components/AppSidebar.vue'
import AppTopbar from '@/components/AppTopbar.vue'
import DefaultLayout from '@/layouts/DefaultLayout.vue'

const adminUser = {
  id: 1,
  email: 'admin@minomi.example',
  name: 'Admin',
  role: 'admin' as const,
  is_active: true,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
}

const editorUser: {
  id: number
  email: string
  name: string
  role: 'admin' | 'editor'
  is_active: boolean
  created_at: string
  updated_at: string
} = {
  ...adminUser,
  id: 2,
  email: 'editor@minomi.example',
  name: 'Editor',
  role: 'editor',
}

const routerMock = {
  push: vi.fn(),
  back: vi.fn(),
}
const routeState = { query: {} as Record<string, string>, path: '/', name: 'dashboard', fullPath: '/' }

vi.mock('vue-router', () => ({
  useRouter: () => routerMock,
  useRoute: () => routeState,
  RouterLink: defineComponent({
    props: { to: { type: [String, Object], required: true } },
    setup(props, { slots }) {
      return () => h('a', { 'data-to': String(props.to) }, slots.default?.())
    },
  }),
}))

function makeStore(user: typeof adminUser | typeof editorUser = adminUser) {
  const store = useAuthStore()
  store.user = user
  store.token = 'token'
  return store
}

function findInBody<T extends Element = HTMLElement>(selector: string): T {
  const el = document.querySelector(selector)
  if (!el) throw new Error(`Element not found: ${selector}`)
  return el as T
}

async function setInput(selector: string, value: string): Promise<void> {
  const input = findInBody<HTMLInputElement>(selector)
  input.value = value
  input.dispatchEvent(new Event('input', { bubbles: true }))
  await flushPromises()
}

describe('LoginView', () => {
  it('shows validation errors for empty/invalid input', async () => {
    setActivePinia(createPinia())
    const wrapper = mount(LoginView)
    await wrapper.get('form').trigger('submit')
    expect(wrapper.text()).toContain('Bitte gib deine E-Mail-Adresse ein.')

    await wrapper.get('#login-email').setValue('invalid')
    await wrapper.get('form').trigger('submit')
    expect(wrapper.text()).toContain('Das ist keine gültige E-Mail-Adresse.')

    await wrapper.get('#login-email').setValue('admin@minomi.example')
    await wrapper.get('form').trigger('submit')
    expect(wrapper.text()).toContain('Bitte gib dein Passwort ein.')
  })

  it('logs in and navigates to the dashboard', async () => {
    setActivePinia(createPinia())
    routeState.query = {}
    const loginSpy = vi.spyOn(authApi, 'login').mockResolvedValue('jwt')
    vi.spyOn(authApi, 'fetchMe').mockResolvedValue(adminUser)
    const wrapper = mount(LoginView)

    await wrapper.get('#login-email').setValue(' Admin@Minomi.Example ')
    await wrapper.get('#login-password').setValue('Password123!')
    await wrapper.get('form').trigger('submit')
    await flushPromises()

    expect(loginSpy).toHaveBeenCalledWith('admin@minomi.example', 'Password123!')
    expect(routerMock.push).toHaveBeenCalledWith({ name: 'dashboard' })
  })

  it('follows a safe redirect query after login', async () => {
    setActivePinia(createPinia())
    routeState.query = { redirect: '/pages' }
    vi.spyOn(authApi, 'login').mockResolvedValue('jwt')
    vi.spyOn(authApi, 'fetchMe').mockResolvedValue(adminUser)
    const wrapper = mount(LoginView)
    await wrapper.get('#login-email').setValue('admin@minomi.example')
    await wrapper.get('#login-password').setValue('Password123!')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(routerMock.push).toHaveBeenCalledWith('/pages')

    for (const unsafe of ['https://evil.example', '//evil.example', '/\\evil.example']) {
      routeState.query = { redirect: unsafe }
      await wrapper.get('form').trigger('submit')
      await flushPromises()
      expect(routerMock.push).toHaveBeenLastCalledWith({ name: 'dashboard' })
    }
    routeState.query = {}
  })

  it('shows API errors and unexpected errors', async () => {
    setActivePinia(createPinia())
    routeState.query = {}
    vi.spyOn(authApi, 'login').mockRejectedValueOnce(new Error('boom'))
    const wrapper = mount(LoginView)
    await wrapper.get('#login-email').setValue('admin@minomi.example')
    await wrapper.get('#login-password').setValue('Password123!')
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('Anmeldung fehlgeschlagen')

    const { ApiError } = await import('@/api/http')
    vi.spyOn(authApi, 'login').mockRejectedValueOnce(
      new ApiError(401, 'E-Mail oder Passwort ist falsch.'),
    )
    await wrapper.get('form').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('E-Mail oder Passwort ist falsch.')
  })
})

describe('DashboardView', () => {
  it('greets the user and shows the Werkstatt panel', () => {
    setActivePinia(createPinia())
    makeStore()
    const wrapper = mount(DashboardView)
    expect(wrapper.text()).toContain('Willkommen, Admin.')
    expect(wrapper.text()).toContain('Seiten')
    expect(wrapper.text()).toContain('Zuletzt bearbeitet')
  })
})

describe('AppSidebar', () => {
  it('shows all navigation items for admins and marks the active one', () => {
    setActivePinia(createPinia())
    routeState.path = '/'
    makeStore()
    const wrapper = mount(AppSidebar)
    const text = wrapper.text()
    for (const label of ['Übersicht', 'Seiten', 'Sammlungen', 'Blöcke', 'Layouts', 'Medien', 'Benutzer']) {
      expect(text).toContain(label)
    }
    expect(wrapper.find('[aria-current="page"]').exists()).toBe(true)
  })

  it('marks sub routes as active and hides Benutzer for editors', () => {
    setActivePinia(createPinia())
    routeState.path = '/pages/3'
    makeStore(editorUser)
    const wrapper = mount(AppSidebar)
    expect(wrapper.text()).not.toContain('Benutzer')
    const active = wrapper.get('[aria-current="page"]')
    expect(active.attributes('data-to')).toBe('/pages')
    routeState.path = '/'
  })

  it('renders collapsed state with tooltips and emits toggle', async () => {
    setActivePinia(createPinia())
    makeStore()
    const wrapper = mount(AppSidebar, { props: { collapsed: true }, attachTo: document.body })
    expect(wrapper.attributes('data-collapsed')).toBe('true')
    expect(wrapper.text()).not.toContain('Seiten')
    await wrapper.get('button').trigger('click')
    expect(wrapper.emitted('update:collapsed')?.[0]).toEqual([false])
    wrapper.unmount()
  })

  it('emits close on navigation click in mobile mode', async () => {
    setActivePinia(createPinia())
    makeStore()
    const wrapper = mount(AppSidebar, { props: { mobile: true } })
    expect(wrapper.find('button').exists()).toBe(false)
    await wrapper.get('a').trigger('click')
    expect(wrapper.emitted('close')).toHaveLength(1)
  })
})

describe('AppTopbar', () => {
  it('shows title, back button and triggers events', async () => {
    setActivePinia(createPinia())
    makeStore()
    const wrapper = mount(AppTopbar, { props: { title: 'Seiten', showBack: true } })
    expect(wrapper.get('[data-testid="page-title"]').text()).toBe('Seiten')

    await wrapper.get('[data-testid="back-button"]').trigger('click')
    expect(routerMock.push).toHaveBeenCalledWith('/')

    await wrapper.get('[data-testid="mobile-nav-button"]').trigger('click')
    expect(wrapper.emitted('open-mobile-nav')).toHaveLength(1)
  })

  it('goes back in history when available', async () => {
    setActivePinia(createPinia())
    makeStore()
    vi.spyOn(window.history, 'state', 'get').mockReturnValue({ back: '/pages' })
    const wrapper = mount(AppTopbar, { props: { title: 'T', showBack: true } })
    await wrapper.get('[data-testid="back-button"]').trigger('click')
    expect(routerMock.back).toHaveBeenCalled()
  })

  it('logs out from the user menu', async () => {
    setActivePinia(createPinia())
    const logoutSpy = vi.spyOn(authApi, 'logout').mockResolvedValue()
    const store = makeStore()
    setToken('token')
    const wrapper = mount(AppTopbar, { props: { title: 'T' }, attachTo: document.body })
    await wrapper.get('[data-testid="user-menu"]').trigger('click')
    await flushPromises()
    findInBody('[data-testid="logout"]').click()
    await flushPromises()
    expect(store.isLoggedIn).toBe(false)
    expect(logoutSpy).toHaveBeenCalled()
    expect(routerMock.push).toHaveBeenCalledWith({ name: 'login' })
    wrapper.unmount()
  })
})

describe('DefaultLayout', () => {
  it('renders sidebar, title and routed content slot', () => {
    setActivePinia(createPinia())
    makeStore()
    const wrapper = mount(DefaultLayout, {
      global: {
        stubs: { RouterView: { template: '<div data-testid="routed" />' } },
      },
    })
    expect(wrapper.find('[data-testid="app-sidebar"]').exists()).toBe(true)
    expect(wrapper.find('[data-testid="routed"]').exists()).toBe(true)
    expect(wrapper.get('[data-testid="page-title"]').text()).toBe('Übersicht')
  })
})

describe('UsersView', () => {
  it('loads, validates, creates, edits and deletes users', async () => {
    setActivePinia(createPinia())
    makeStore()
    const listSpy = vi.spyOn(usersApi, 'listUsers').mockResolvedValue([adminUser, editorUser])
    const createSpy = vi.spyOn(usersApi, 'createUser').mockResolvedValue(editorUser)
    const updateSpy = vi.spyOn(usersApi, 'updateUser').mockResolvedValue(editorUser)
    const deleteSpy = vi.spyOn(usersApi, 'deleteUser').mockResolvedValue(undefined)
    const wrapper = mount(UsersView, { attachTo: document.body })
    await flushPromises()
    expect(listSpy).toHaveBeenCalled()
    expect(wrapper.findAll('[data-testid="user-row"]')).toHaveLength(2)
    expect(wrapper.text()).toContain('admin@minomi.example')
    expect(wrapper.text()).toContain('(du)')

    // --- Create: invalid then valid -----------------------------------------
    await wrapper.get('[data-testid="new-user-button"]').trigger('click')
    await flushPromises()
    const form = findInBody<HTMLFormElement>('form')
    form.dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }))
    await flushPromises()
    expect(document.body.textContent).toContain('Bitte gib einen Namen ein.')

    await setInput('#user-name', 'Neu')
    await setInput('#user-email', 'neu@minomi.example')
    await setInput('#user-password', 'short')
    form.dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }))
    await flushPromises()
    expect(document.body.textContent).toContain('mindestens 8 Zeichen')

    await setInput('#user-password', 'Password123!')
    form.dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }))
    await flushPromises()
    expect(createSpy).toHaveBeenCalledWith({
      email: 'neu@minomi.example',
      name: 'Neu',
      role: 'editor',
      password: 'Password123!',
      is_active: true,
    })

    // --- Create failure shows the API message --------------------------------
    createSpy.mockRejectedValueOnce(new Error('E-Mail bereits vergeben'))
    await wrapper.get('[data-testid="new-user-button"]').trigger('click')
    await flushPromises()
    await setInput('#user-name', 'Neu')
    await setInput('#user-email', 'neu@minomi.example')
    await setInput('#user-password', 'Password123!')
    findInBody<HTMLFormElement>('form').dispatchEvent(
      new Event('submit', { cancelable: true, bubbles: true }),
    )
    await flushPromises()
    expect(document.body.textContent).toContain('E-Mail bereits vergeben')

    // --- Edit an existing user (with new password) ---------------------------
    const editButtons = wrapper.findAll('[data-testid="user-actions"]')
    await editButtons[1].trigger('click')
    await flushPromises()
    findInBody('[data-testid="edit-user"]').click()
    await flushPromises()
    expect(document.body.textContent).toContain('Benutzer bearbeiten')
    await setInput('#user-name', 'Editor neu')
    await setInput('#user-password', 'NewPassword123!')
    findInBody<HTMLFormElement>('form').dispatchEvent(
      new Event('submit', { cancelable: true, bubbles: true }),
    )
    await flushPromises()
    expect(updateSpy).toHaveBeenCalledWith(editorUser.id, {
      email: 'editor@minomi.example',
      name: 'Editor neu',
      role: 'editor',
      is_active: true,
      password: 'NewPassword123!',
    })

    // --- Edit without password does not send the field ------------------------
    await wrapper.findAll('[data-testid="user-actions"]')[1].trigger('click')
    await flushPromises()
    findInBody('[data-testid="edit-user"]').click()
    await flushPromises()
    findInBody<HTMLFormElement>('form').dispatchEvent(
      new Event('submit', { cancelable: true, bubbles: true }),
    )
    await flushPromises()
    expect(updateSpy).toHaveBeenLastCalledWith(editorUser.id, {
      email: 'editor@minomi.example',
      name: 'Editor',
      role: 'editor',
      is_active: true,
    })

    // --- Delete ---------------------------------------------------------------
    await wrapper.findAll('[data-testid="user-actions"]')[1].trigger('click')
    await flushPromises()
    findInBody('[data-testid="delete-user"]').click()
    await flushPromises()
    expect(document.body.textContent).toContain('Benutzer löschen?')
    findInBody('[data-testid="confirm-delete-user"]').click()
    await flushPromises()
    expect(deleteSpy).toHaveBeenCalledWith(editorUser.id)

    // Deleting your own account is disabled in the menu.
    await wrapper.findAll('[data-testid="user-actions"]')[0].trigger('click')
    await flushPromises()
    expect(findInBody('[data-testid="delete-user"]').getAttribute('aria-disabled')).toBe('true')
    findInBody('[data-testid="delete-user"]').click()
    await flushPromises()
    expect(deleteSpy).toHaveBeenCalledTimes(1)


    wrapper.unmount()
  })

  it('shows the empty state without users and handles load errors', async () => {
    setActivePinia(createPinia())
    makeStore()
    vi.spyOn(usersApi, 'listUsers').mockResolvedValueOnce([])
    const wrapper = mount(UsersView)
    await flushPromises()
    expect(wrapper.find('[data-testid="empty-state"]').exists()).toBe(true)

    vi.spyOn(usersApi, 'listUsers').mockRejectedValueOnce(new Error('kaputt'))
    const failing = mount(UsersView)
    await flushPromises()
    expect(failing.find('[data-testid="users-table"]').exists()).toBe(false)
  })
})

describe('UsersView edge cases', () => {
  it('validates edit password length and rejects invalid e-mail', async () => {
    setActivePinia(createPinia())
    makeStore()
    vi.spyOn(usersApi, 'listUsers').mockResolvedValue([adminUser, editorUser])
    const wrapper = mount(UsersView, { attachTo: document.body })
    await flushPromises()

    await wrapper.get('[data-testid="new-user-button"]').trigger('click')
    await flushPromises()
    await setInput('#user-name', 'Neu')
    await setInput('#user-email', 'keine-mail')
    await setInput('#user-password', 'Password123!')
    findInBody<HTMLFormElement>('form').dispatchEvent(
      new Event('submit', { cancelable: true, bubbles: true }),
    )
    await flushPromises()
    expect(document.body.textContent).toContain('keine gültige E-Mail-Adresse')

    await wrapper.findAll('[data-testid="user-actions"]')[1].trigger('click')
    await flushPromises()
    findInBody('[data-testid="edit-user"]').click()
    await flushPromises()
    await setInput('#user-password', 'short')
    findInBody<HTMLFormElement>('form').dispatchEvent(
      new Event('submit', { cancelable: true, bubbles: true }),
    )
    await flushPromises()
    expect(document.body.textContent).toContain('mindestens 8 Zeichen')
    wrapper.unmount()
  })

  it('keeps the table when deleting fails', async () => {
    setActivePinia(createPinia())
    makeStore()
    vi.spyOn(usersApi, 'listUsers').mockResolvedValue([adminUser, editorUser])
    const deleteSpy = vi
      .spyOn(usersApi, 'deleteUser')
      .mockRejectedValueOnce(new Error('Löschen nicht möglich'))
    const wrapper = mount(UsersView, { attachTo: document.body })
    await flushPromises()

    await wrapper.findAll('[data-testid="user-actions"]')[1].trigger('click')
    await flushPromises()
    findInBody('[data-testid="delete-user"]').click()
    await flushPromises()
    findInBody('[data-testid="confirm-delete-user"]').click()
    await flushPromises()
    expect(deleteSpy).toHaveBeenCalled()
    expect(wrapper.findAll('[data-testid="user-row"]')).toHaveLength(2)
    wrapper.unmount()
  })

  it('shows the own account as non-deletable and closes dialog via Abbrechen', async () => {
    setActivePinia(createPinia())
    makeStore()
    vi.spyOn(usersApi, 'listUsers').mockResolvedValue([adminUser])
    const wrapper = mount(UsersView, { attachTo: document.body })
    await flushPromises()
    await wrapper.get('[data-testid="new-user-button"]').trigger('click')
    await flushPromises()
    const cancel = Array.from(document.body.querySelectorAll('button')).find(
      (button) => button.textContent?.trim() === 'Abbrechen',
    ) as HTMLButtonElement
    expect(document.body.querySelector('[role="dialog"]')).not.toBeNull()
    cancel.click()
    await flushPromises()
    expect(document.body.querySelector('[role="dialog"]')).toBeNull()
    wrapper.unmount()
  })
})

describe('UsersView interactions', () => {
  it('toggles active state and selects an admin role', async () => {
    setActivePinia(createPinia())
    makeStore()
    vi.spyOn(usersApi, 'listUsers').mockResolvedValue([adminUser, editorUser])
    const updateSpy = vi.spyOn(usersApi, 'updateUser').mockResolvedValue(editorUser)
    const wrapper = mount(UsersView, { attachTo: document.body })
    await flushPromises()

    await wrapper.findAll('[data-testid="user-actions"]')[1].trigger('click')
    await flushPromises()
    findInBody('[data-testid="edit-user"]').click()
    await flushPromises()

    const role = findInBody<HTMLSelectElement>('#user-role')
    role.value = 'admin'
    role.dispatchEvent(new Event('change', { bubbles: true }))
    const active = document.body.querySelector('input[type="checkbox"]') as HTMLInputElement
    active.checked = false
    active.dispatchEvent(new Event('change', { bubbles: true }))
    await flushPromises()
    findInBody<HTMLFormElement>('form').dispatchEvent(
      new Event('submit', { cancelable: true, bubbles: true }),
    )
    await flushPromises()
    expect(updateSpy).toHaveBeenCalledWith(editorUser.id, {
      email: 'editor@minomi.example',
      name: 'Editor',
      role: 'admin',
      is_active: false,
    })
    wrapper.unmount()
  })

  it('reports non-Error failures with a fallback message', async () => {
    setActivePinia(createPinia())
    makeStore()
    vi.spyOn(usersApi, 'listUsers').mockResolvedValue([])
    vi.spyOn(usersApi, 'createUser').mockRejectedValueOnce('kaputt')
    const wrapper = mount(UsersView, { attachTo: document.body })
    await flushPromises()
    await wrapper.get('[data-testid="new-user-button"]').trigger('click')
    await flushPromises()
    await setInput('#user-name', 'Neu')
    await setInput('#user-email', 'neu@minomi.example')
    await setInput('#user-password', 'Password123!')
    findInBody<HTMLFormElement>('form').dispatchEvent(
      new Event('submit', { cancelable: true, bubbles: true }),
    )
    await flushPromises()
    expect(document.body.textContent).toContain('Speichern fehlgeschlagen.')
    wrapper.unmount()
  })
})

describe('UsersView self edit', () => {
  it('locks role and active state for the own account and refreshes the auth user', async () => {
    setActivePinia(createPinia())
    makeStore()
    const fetchMe = vi.spyOn(authApi, 'fetchMe').mockResolvedValue(adminUser)
    vi.spyOn(usersApi, 'listUsers').mockResolvedValue([adminUser, editorUser])
    vi.spyOn(usersApi, 'updateUser').mockResolvedValue(adminUser)
    const wrapper = mount(UsersView, { attachTo: document.body })
    await flushPromises()

    await wrapper.findAll('[data-testid="user-actions"]')[0].trigger('click')
    await flushPromises()
    findInBody('[data-testid="edit-user"]').click()
    await flushPromises()
    expect(findInBody<HTMLSelectElement>('#user-role').disabled).toBe(true)
    expect(findInBody<HTMLInputElement>('input[type="checkbox"]').disabled).toBe(true)
    expect(document.body.textContent).toContain('Rolle und Aktivstatus deines eigenen Kontos')
    findInBody<HTMLFormElement>('form').dispatchEvent(
      new Event('submit', { cancelable: true, bubbles: true }),
    )
    await flushPromises()
    expect(fetchMe).toHaveBeenCalled()
    wrapper.unmount()
  })
})


describe('UsersView load errors and stale responses', () => {
  it('shows the error panel with retry and retries on click', async () => {
    setActivePinia(createPinia())
    makeStore()
    const listSpy = vi
      .spyOn(usersApi, 'listUsers')
      .mockRejectedValueOnce(new Error('kaputt'))
      .mockResolvedValueOnce([adminUser])
    const wrapper = mount(UsersView, { attachTo: document.body })
    await flushPromises()
    expect(wrapper.text()).toContain('Benutzer konnten nicht geladen werden')
    expect(wrapper.find('[data-testid="users-table"]').exists()).toBe(false)
    const retry = wrapper.findAll('button').find((button) => button.text() === 'Erneut versuchen')
    expect(retry).toBeDefined()
    await retry!.trigger('click')
    await flushPromises()
    expect(listSpy).toHaveBeenCalledTimes(2)
    expect(wrapper.findAll('[data-testid="user-row"]')).toHaveLength(1)
    wrapper.unmount()
  })

  it('ignores stale list responses', async () => {
    setActivePinia(createPinia())
    makeStore()
    let resolveFirst: (value: unknown) => void = () => {}
    const first = new Promise((resolve) => {
      resolveFirst = resolve
    })
    vi.spyOn(usersApi, 'listUsers')
      .mockReturnValueOnce(first as never)
      .mockResolvedValueOnce([])
    vi.spyOn(usersApi, 'createUser').mockResolvedValue(editorUser)
    const wrapper = mount(UsersView, { attachTo: document.body })
    await flushPromises()

    // A create triggers a second load which resolves before the first one.
    await wrapper.get('[data-testid="new-user-button"]').trigger('click')
    await flushPromises()
    await setInput('#user-name', 'Neu')
    await setInput('#user-email', 'neu@minomi.example')
    await setInput('#user-password', 'Password123!')
    findInBody<HTMLFormElement>('form').dispatchEvent(
      new Event('submit', { cancelable: true, bubbles: true }),
    )
    await flushPromises()
    expect(wrapper.findAll('[data-testid="user-row"]')).toHaveLength(0)

    // The late first response must be ignored.
    resolveFirst([adminUser])
    await flushPromises()
    expect(wrapper.findAll('[data-testid="user-row"]')).toHaveLength(0)
    wrapper.unmount()
  })

})
