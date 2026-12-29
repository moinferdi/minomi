/**
 * TypeScript types matching the Pydantic schemas of the backend.
 */

export type Role = 'admin' | 'editor'
export type ContentStatus = 'draft' | 'published'

export interface User {
  id: number
  email: string
  name: string
  role: Role
  is_active: boolean
  created_at: string
  updated_at: string
}

export interface UserPayload {
  email: string
  name: string
  role: Role
  password?: string
  is_active?: boolean
}

export interface UserCreatePayload extends UserPayload {
  password: string
}

export interface MediaItem {
  id: number
  filename: string
  original_filename: string | null
  url: string
  content_type: string
  size_bytes: number
  alt_text: string | null
  created_at: string
}

export interface MediaUpdatePayload {
  alt_text?: string | null
  original_filename?: string | null
}
