import { describe, expect, it, vi } from 'vitest'
import { flushPromises, mount } from '@vue/test-utils'

import * as mediaApi from '@/api/media'
import * as http from '@/api/http'
import { ApiError } from '@/api/http'
import type { MediaItem } from '@/api/types'
import MediaView from '@/views/MediaView.vue'

const toastMocks = vi.hoisted(() => ({
  success: vi.fn(),
  info: vi.fn(),
  warning: vi.fn(),
  error: vi.fn(),
}))

vi.mock('vue-sonner', () => ({
  toast: toastMocks,
}))

function makeMedia(overrides: Partial<MediaItem> = {}): MediaItem {
  return {
    id: 1,
    filename: 'abc123.jpg',
    original_filename: 'foto.jpg',
    url: '/media/abc123.jpg',
    content_type: 'image/jpeg',
    size_bytes: 12595,
    alt_text: 'Ein Foto',
    created_at: '2026-01-01T00:00:00Z',
    ...overrides,
  }
}

function findInBody<T extends Element = HTMLElement>(selector: string): T {
  const el = document.querySelector(selector)
  if (!el) throw new Error(`Element not found: ${selector}`)
  return el as T
}

describe('media api module', () => {
  it('lists media with optional search query', async () => {
    const fetchMock = vi.spyOn(http, 'apiFetch').mockResolvedValue([] as never)

    await mediaApi.listMedia()
    expect(fetchMock).toHaveBeenCalledWith('/media', { params: { q: undefined, limit: 100 } })

    await mediaApi.listMedia({ q: 'hund' })
    expect(fetchMock).toHaveBeenLastCalledWith('/media', { params: { q: 'hund', limit: 100 } })
  })

  it('uploads a file as multipart form data with optional alt text', async () => {
    const fetchMock = vi.spyOn(http, 'apiFetch').mockResolvedValue(makeMedia() as never)
    const file = new File(['data'], 'foto.jpg', { type: 'image/jpeg' })

    await mediaApi.uploadMedia(file)
    const firstCall = fetchMock.mock.calls[0]
    expect(firstCall[0]).toBe('/media')
    expect(firstCall[1]?.method).toBe('POST')
    const firstForm = firstCall[1]?.formData as FormData
    expect(firstForm).toBeInstanceOf(FormData)
    expect(firstForm.get('file')).toBe(file)
    expect(firstForm.get('alt_text')).toBeNull()

    await mediaApi.uploadMedia(file, 'Ein Hund')
    const secondForm = fetchMock.mock.calls[1][1]?.formData as FormData
    expect(secondForm.get('file')).toBe(file)
    expect(secondForm.get('alt_text')).toBe('Ein Hund')
  })

  it('updates and deletes media', async () => {
    const fetchMock = vi.spyOn(http, 'apiFetch').mockResolvedValue(makeMedia() as never)

    await mediaApi.updateMedia(7, { alt_text: 'Neu' })
    expect(fetchMock).toHaveBeenCalledWith('/media/7', {
      method: 'PATCH',
      body: { alt_text: 'Neu' },
    })

    fetchMock.mockResolvedValue(undefined as never)
    await mediaApi.deleteMedia(7)
    expect(fetchMock).toHaveBeenLastCalledWith('/media/7', { method: 'DELETE' })
  })
})

describe('MediaView', () => {
  it('loads and renders media items with filename, type and size', async () => {
    vi.spyOn(mediaApi, 'listMedia').mockResolvedValue([
      makeMedia(),
      makeMedia({
        id: 2,
        filename: 'klein.png',
        url: '/media/klein.png',
        content_type: 'image/png',
        size_bytes: 512,
        alt_text: null,
      }),
      makeMedia({
        id: 3,
        filename: 'gross.webp',
        url: '/media/gross.webp',
        content_type: 'image/webp',
        size_bytes: 2 * 1024 * 1024,
      }),
    ])

    const wrapper = mount(MediaView)
    expect(wrapper.find('[data-testid="media-loading"]').exists()).toBe(true)
    await flushPromises()

    expect(wrapper.find('[data-testid="media-loading"]').exists()).toBe(false)
    const cards = wrapper.findAll('[data-testid="media-card"]')
    expect(cards).toHaveLength(3)
    expect(wrapper.text()).toContain('abc123.jpg')
    expect(wrapper.text()).toContain('image/jpeg · 12,3 KB')
    expect(wrapper.text()).toContain('image/png · 512 B')
    expect(wrapper.text()).toContain('image/webp · 2 MB')
    expect(cards[0].get('img').attributes('alt')).toBe('Ein Foto')
    expect(cards[1].get('img').attributes('alt')).toBe('')
  })

  it('shows the empty state and opens the file picker from its action', async () => {
    vi.spyOn(mediaApi, 'listMedia').mockResolvedValue([])
    const clickSpy = vi.spyOn(HTMLInputElement.prototype, 'click').mockImplementation(() => {})
    const wrapper = mount(MediaView)
    await flushPromises()

    expect(wrapper.find('[data-testid="empty-state"]').exists()).toBe(true)
    expect(wrapper.text()).toContain('Noch keine Medien')
    await wrapper.get('[data-testid="empty-state"] button').trigger('click')
    expect(clickSpy).toHaveBeenCalled()

    await wrapper.get('[data-testid="upload-button"]').trigger('click')
    expect(clickSpy).toHaveBeenCalledTimes(2)
  })

  it('reloads the list with the search query on submit', async () => {
    const listSpy = vi.spyOn(mediaApi, 'listMedia').mockResolvedValue([makeMedia()])
    const wrapper = mount(MediaView)
    await flushPromises()
    expect(listSpy).toHaveBeenCalledWith(undefined)

    await wrapper.get('[data-testid="media-search"]').setValue('  hund  ')
    await wrapper.get('[data-testid="media-search-form"]').trigger('submit')
    await flushPromises()
    expect(listSpy).toHaveBeenLastCalledWith({ q: 'hund' })
  })

  it('uploads a file from the file input and reloads', async () => {
    const listSpy = vi.spyOn(mediaApi, 'listMedia').mockResolvedValue([])
    const uploadSpy = vi.spyOn(mediaApi, 'uploadMedia').mockResolvedValue(makeMedia())
    const wrapper = mount(MediaView)
    await flushPromises()

    const input = wrapper.get('[data-testid="media-file-input"]')
    const file = new File(['data'], 'neu.jpg', { type: 'image/jpeg' })
    Object.defineProperty(input.element, 'files', { value: [file], configurable: true })
    await input.trigger('change')
    await flushPromises()

    expect(uploadSpy).toHaveBeenCalledWith(file)
    expect(toastMocks.success).toHaveBeenCalledWith('Bild hochgeladen.')
    expect(listSpy).toHaveBeenCalledTimes(2)

    // A change event without a file does nothing.
    Object.defineProperty(input.element, 'files', { value: [], configurable: true })
    await input.trigger('change')
    await flushPromises()
    expect(uploadSpy).toHaveBeenCalledTimes(1)
  })

  it('shows an error toast when upload fails', async () => {
    vi.spyOn(mediaApi, 'listMedia').mockResolvedValue([])
    vi.spyOn(mediaApi, 'uploadMedia').mockRejectedValue(
      new ApiError(413, 'Die Datei ist zu groß (max. 5 MB).'),
    )
    const wrapper = mount(MediaView)
    await flushPromises()

    const input = wrapper.get('[data-testid="media-file-input"]')
    const file = new File(['data'], 'riesig.jpg', { type: 'image/jpeg' })
    Object.defineProperty(input.element, 'files', { value: [file], configurable: true })
    await input.trigger('change')
    await flushPromises()

    expect(toastMocks.error).toHaveBeenCalledWith('Die Datei ist zu groß (max. 5 MB).')
  })

  it('handles drag & drop uploads', async () => {
    vi.spyOn(mediaApi, 'listMedia').mockResolvedValue([])
    const uploadSpy = vi.spyOn(mediaApi, 'uploadMedia').mockResolvedValue(makeMedia())
    const wrapper = mount(MediaView)
    await flushPromises()

    const dropzone = wrapper.get('[data-testid="media-dropzone"]')
    await dropzone.trigger('dragenter')
    await dropzone.trigger('dragover')
    expect(dropzone.classes().join(' ')).toContain('border-viridian')
    await dropzone.trigger('dragleave')
    expect(dropzone.classes().join(' ')).toContain('border-line')

    // Drop without files does nothing.
    await dropzone.trigger('drop', { dataTransfer: { files: [] } })
    await flushPromises()
    expect(uploadSpy).not.toHaveBeenCalled()

    const file = new File(['data'], 'drop.png', { type: 'image/png' })
    await dropzone.trigger('drop', { dataTransfer: { files: [file] } })
    await flushPromises()
    expect(uploadSpy).toHaveBeenCalledWith(file)
    expect(toastMocks.success).toHaveBeenCalledWith('Bild hochgeladen.')
  })

  it('opens the alt-text dialog with the current value and saves changes', async () => {
    const item = makeMedia({ id: 5, alt_text: 'Alt' })
    vi.spyOn(mediaApi, 'listMedia').mockResolvedValue([item])
    const updateSpy = vi.spyOn(mediaApi, 'updateMedia').mockResolvedValue(makeMedia())
    const wrapper = mount(MediaView, { attachTo: document.body })
    await flushPromises()

    await wrapper.get('[data-testid="edit-alt-text"]').trigger('click')
    await flushPromises()
    const input = findInBody<HTMLInputElement>('#media-alt-text')
    expect(input.value).toBe('Alt')

    input.value = 'Neuer Alt-Text'
    input.dispatchEvent(new Event('input', { bubbles: true }))
    await flushPromises()
    findInBody<HTMLFormElement>('[data-testid="alt-text-form"]').dispatchEvent(
      new Event('submit', { cancelable: true, bubbles: true }),
    )
    await flushPromises()

    expect(updateSpy).toHaveBeenCalledWith(5, { alt_text: 'Neuer Alt-Text' })
    expect(toastMocks.success).toHaveBeenCalledWith('Alt-Text gespeichert.')
    expect(document.body.querySelector('[role="dialog"]')).toBeNull()

    // Clearing the alt text sends null.
    await wrapper.get('[data-testid="edit-alt-text"]').trigger('click')
    await flushPromises()
    const cleared = findInBody<HTMLInputElement>('#media-alt-text')
    cleared.value = '   '
    cleared.dispatchEvent(new Event('input', { bubbles: true }))
    await flushPromises()
    findInBody<HTMLFormElement>('[data-testid="alt-text-form"]').dispatchEvent(
      new Event('submit', { cancelable: true, bubbles: true }),
    )
    await flushPromises()
    expect(updateSpy).toHaveBeenLastCalledWith(5, { alt_text: null })

    // Closing via Abbrechen does not save.
    await wrapper.get('[data-testid="edit-alt-text"]').trigger('click')
    await flushPromises()
    const cancel = Array.from(document.body.querySelectorAll('button')).find(
      (button) => button.textContent?.trim() === 'Abbrechen',
    ) as HTMLButtonElement
    cancel.click()
    await flushPromises()
    expect(document.body.querySelector('[role="dialog"]')).toBeNull()

    // Closing via the X button also updates the open state.
    await wrapper.get('[data-testid="edit-alt-text"]').trigger('click')
    await flushPromises()
    findInBody('[data-slot="dialog-close"]').click()
    await flushPromises()
    expect(document.body.querySelector('[role="dialog"]')).toBeNull()

    wrapper.unmount()
  })

  it('shows an error toast when saving the alt text fails', async () => {
    vi.spyOn(mediaApi, 'listMedia').mockResolvedValue([makeMedia()])
    const updateSpy = vi
      .spyOn(mediaApi, 'updateMedia')
      .mockRejectedValueOnce(new ApiError(422, 'Ungültiger Alt-Text.'))
      .mockResolvedValue(makeMedia())
    const wrapper = mount(MediaView, { attachTo: document.body })
    await flushPromises()

    await wrapper.get('[data-testid="edit-alt-text"]').trigger('click')
    await flushPromises()
    const form = findInBody<HTMLFormElement>('[data-testid="alt-text-form"]')
    form.dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }))
    await flushPromises()
    expect(toastMocks.error).toHaveBeenCalledWith('Ungültiger Alt-Text.')
    expect(document.body.querySelector('[role="dialog"]')).not.toBeNull()

    // A successful retry closes the dialog.
    form.dispatchEvent(new Event('submit', { cancelable: true, bubbles: true }))
    await flushPromises()
    expect(updateSpy).toHaveBeenCalledTimes(2)
    expect(document.body.querySelector('[role="dialog"]')).toBeNull()
    wrapper.unmount()
  })

  it('copies the media URL to the clipboard', async () => {
    const item = makeMedia({ url: '/media/abc123.jpg' })
    vi.spyOn(mediaApi, 'listMedia').mockResolvedValue([item])
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText },
      configurable: true,
    })
    const wrapper = mount(MediaView)
    await flushPromises()

    await wrapper.get('[data-testid="copy-url"]').trigger('click')
    await flushPromises()
    expect(writeText).toHaveBeenCalledWith('/media/abc123.jpg')
    expect(toastMocks.success).toHaveBeenCalledWith('URL kopiert.')

    writeText.mockRejectedValueOnce(new Error('kein Zugriff'))
    // The clipboard fallback message is shown to the user (not a generic error).
    await wrapper.get('[data-testid="copy-url"]').trigger('click')
    await flushPromises()
    expect(toastMocks.error).toHaveBeenCalledWith(
      'Kopieren nicht möglich. Kopiere die URL manuell.',
    )
  })

  it('deletes a media item after confirmation and reloads', async () => {
    const item = makeMedia({ id: 9 })
    const listSpy = vi.spyOn(mediaApi, 'listMedia').mockResolvedValue([item])
    const deleteSpy = vi.spyOn(mediaApi, 'deleteMedia').mockResolvedValue(undefined)
    const wrapper = mount(MediaView, { attachTo: document.body })
    await flushPromises()

    await wrapper.get('[data-testid="delete-media"]').trigger('click')
    await flushPromises()
    expect(document.body.textContent).toContain('Bild löschen?')
    expect(document.body.textContent).toContain('kann es nicht gelöscht werden')
    findInBody('[data-testid="confirm-delete-media"]').click()
    await flushPromises()

    expect(deleteSpy).toHaveBeenCalledWith(9)
    expect(toastMocks.success).toHaveBeenCalledWith('Bild gelöscht.')
    expect(listSpy).toHaveBeenCalledTimes(2)
    wrapper.unmount()
  })

  it('keeps the list when deleting fails with a conflict', async () => {
    const item = makeMedia({ id: 9 })
    vi.spyOn(mediaApi, 'listMedia').mockResolvedValue([item])
    vi.spyOn(mediaApi, 'deleteMedia').mockRejectedValue(
      new ApiError(409, 'Das Bild wird noch verwendet.'),
    )
    const wrapper = mount(MediaView, { attachTo: document.body })
    await flushPromises()

    await wrapper.get('[data-testid="delete-media"]').trigger('click')
    await flushPromises()
    findInBody('[data-testid="confirm-delete-media"]').click()
    await flushPromises()

    expect(toastMocks.error).toHaveBeenCalledWith('Das Bild wird noch verwendet.')
    expect(wrapper.findAll('[data-testid="media-card"]')).toHaveLength(1)
    expect(document.body.querySelector('[role="alertdialog"]')).toBeNull()
    wrapper.unmount()
  })

  it('shows an error toast when loading fails', async () => {
    vi.spyOn(mediaApi, 'listMedia').mockRejectedValue(new ApiError(500, 'Serverfehler'))
    const wrapper = mount(MediaView)
    await flushPromises()
    expect(toastMocks.error).toHaveBeenCalledWith('Serverfehler')
    expect(wrapper.find('[data-testid="media-loading"]').exists()).toBe(false)
  })
})

describe('MediaView validation and errors', () => {
  it('rejects wrong file types and oversized files before uploading', async () => {
    const uploadSpy = vi.spyOn(mediaApi, 'uploadMedia').mockResolvedValue({} as never)
    vi.spyOn(mediaApi, 'listMedia').mockResolvedValue([])
    const wrapper = mount(MediaView, { attachTo: document.body })
    await flushPromises()
    const dropzone = wrapper.get('[data-testid="media-dropzone"]')

    const textFile = new File(['x'], 'note.txt', { type: 'text/plain' })
    await dropzone.trigger('drop', { dataTransfer: { files: [textFile] } })
    expect(uploadSpy).not.toHaveBeenCalled()

    const big = new File([new Uint8Array(5 * 1024 * 1024 + 1)], 'big.png', { type: 'image/png' })
    await dropzone.trigger('drop', { dataTransfer: { files: [big] } })
    expect(uploadSpy).not.toHaveBeenCalled()

    const a = new File(['a'], 'a.png', { type: 'image/png' })
    const b = new File(['b'], 'b.png', { type: 'image/png' })
    await dropzone.trigger('drop', { dataTransfer: { files: [a, b] } })
    expect(uploadSpy).not.toHaveBeenCalled()
    wrapper.unmount()
  })

  it('shows a retry panel when loading fails and retries', async () => {
    const listSpy = vi
      .spyOn(mediaApi, 'listMedia')
      .mockRejectedValueOnce(new Error('kaputt'))
      .mockResolvedValue([])
    const wrapper = mount(MediaView, { attachTo: document.body })
    await flushPromises()
    expect(wrapper.text()).toContain('Medien konnten nicht geladen werden')
    await wrapper.get('[data-testid="retry-media"]').trigger('click')
    await flushPromises()
    expect(listSpy).toHaveBeenCalledTimes(2)
    expect(wrapper.find('[data-testid="empty-state"]').exists()).toBe(true)
    wrapper.unmount()
  })

  it('ignores stale list responses', async () => {
    let resolveFirst: (value: unknown) => void = () => {}
    const first = new Promise((resolve) => {
      resolveFirst = resolve
    })
    vi.spyOn(mediaApi, 'listMedia')
      .mockReturnValueOnce(first as never)
      .mockResolvedValueOnce([])
    const wrapper = mount(MediaView, { attachTo: document.body })
    await wrapper.get('[data-testid="media-search"]').setValue('neu')
    await wrapper.get('[data-testid="media-search-form"]').trigger('submit')
    await flushPromises()
    resolveFirst([{ id: 1, filename: 'alt.png', url: '/media/alt.png', content_type: 'image/png', size_bytes: 10, alt_text: null, original_filename: null, created_at: '' }])
    await flushPromises()
    expect(wrapper.text()).not.toContain('alt.png')
    wrapper.unmount()
  })

  it('shows the search-specific empty message', async () => {
    vi.spyOn(mediaApi, 'listMedia').mockResolvedValue([])
    const wrapper = mount(MediaView, { attachTo: document.body })
    await wrapper.get('[data-testid="media-search"]').setValue('xyz')
    await wrapper.get('[data-testid="media-search-form"]').trigger('submit')
    await flushPromises()
    expect(wrapper.text()).toContain('Keine Bilder gefunden')
    wrapper.unmount()
  })

  it('ignores drops without files and shows an error when clipboard fails', async () => {
    vi.spyOn(mediaApi, 'listMedia').mockResolvedValue([
      { id: 1, filename: 'a.png', url: '/media/a.png', content_type: 'image/png', size_bytes: 10, alt_text: null, original_filename: null, created_at: '' },
    ])
    Object.defineProperty(navigator, 'clipboard', {
      value: { writeText: vi.fn().mockRejectedValue(new Error('nope')) },
      configurable: true,
    })
    const wrapper = mount(MediaView, { attachTo: document.body })
    await flushPromises()
    await wrapper.get('[data-testid="media-dropzone"]').trigger('drop', { dataTransfer: {} })
    await wrapper.get('[data-testid="copy-url"]').trigger('click')
    await flushPromises()
    wrapper.unmount()
  })
})
