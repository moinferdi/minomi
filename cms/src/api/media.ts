import { apiFetch } from './http'
import type { MediaItem, MediaUpdatePayload } from './types'

export interface ListMediaParams {
  q?: string
}

export function listMedia(params?: ListMediaParams): Promise<MediaItem[]> {
  return apiFetch<MediaItem[]>('/media', {
    params: { q: params?.q, limit: 100 },
  })
}

export function uploadMedia(file: File, altText?: string): Promise<MediaItem> {
  const formData = new FormData()
  formData.append('file', file)
  if (altText) formData.append('alt_text', altText)
  return apiFetch<MediaItem>('/media', { method: 'POST', formData })
}

export function updateMedia(id: number, payload: MediaUpdatePayload): Promise<MediaItem> {
  return apiFetch<MediaItem>(`/media/${id}`, { method: 'PATCH', body: payload })
}

export function deleteMedia(id: number): Promise<void> {
  return apiFetch<void>(`/media/${id}`, { method: 'DELETE' })
}
