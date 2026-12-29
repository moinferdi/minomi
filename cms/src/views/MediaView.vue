<script setup lang="ts">
import { onMounted, ref } from 'vue'
import { Copy, ImagePlus, Search, Trash2, Upload } from '@lucide/vue'

import { deleteMedia, listMedia, updateMedia, uploadMedia } from '@/api/media'
import type { MediaItem } from '@/api/types'
import { useToast } from '@/composables/useToast'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Skeleton } from '@/components/ui/skeleton'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from '@/components/ui/alert-dialog'
import EmptyState from '@/components/EmptyState.vue'

const { showSuccess, showError } = useToast()

const items = ref<MediaItem[]>([])
const loading = ref(true)
const loadError = ref(false)
const q = ref('')
const uploading = ref(false)
const fileInput = ref<HTMLInputElement | null>(null)
const dragActive = ref(false)
let dragDepth = 0
let loadSequence = 0

const ALLOWED_TYPES = ['image/jpeg', 'image/png', 'image/webp']
const MAX_BYTES = 5 * 1024 * 1024

/** Human readable file size in German notation, e.g. "12,3 KB". */
function formatSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) {
    return `${(bytes / 1024).toLocaleString('de-DE', { maximumFractionDigits: 1 })} KB`
  }
  return `${(bytes / (1024 * 1024)).toLocaleString('de-DE', { maximumFractionDigits: 1 })} MB`
}

async function load(): Promise<void> {
  const sequence = ++loadSequence
  loading.value = true
  loadError.value = false
  try {
    const term = q.value.trim()
    const result = await listMedia(term ? { q: term } : undefined)
    if (sequence !== loadSequence) return
    items.value = result
  } catch (error) {
    if (sequence !== loadSequence) return
    loadError.value = true
    showError(error)
  } finally {
    if (sequence === loadSequence) loading.value = false
  }
}

onMounted(load)

// --- Upload -----------------------------------------------------------------
function openFilePicker(): void {
  fileInput.value?.click()
}

function validateFile(file: File): string | null {
  if (!ALLOWED_TYPES.includes(file.type)) {
    return 'Es sind nur Bilder im Format JPEG, PNG oder WebP erlaubt.'
  }
  if (file.size > MAX_BYTES) {
    return 'Die Datei ist zu groß (maximal 5 MB).'
  }
  return null
}

async function uploadFile(file: File): Promise<void> {
  if (uploading.value) return
  const problem = validateFile(file)
  if (problem) {
    showError(new Error(problem))
    return
  }
  uploading.value = true
  try {
    await uploadMedia(file)
    showSuccess('Bild hochgeladen.')
    await load()
  } catch (error) {
    showError(error)
  } finally {
    uploading.value = false
  }
}

async function onFileChange(event: Event): Promise<void> {
  const input = event.target as HTMLInputElement
  const file = input.files?.[0]
  if (!file) return
  await uploadFile(file)
  input.value = ''
}

function onDragEnter(event: DragEvent): void {
  event.preventDefault()
  dragDepth += 1
  dragActive.value = true
}

function onDragOver(event: DragEvent): void {
  event.preventDefault()
}

function onDragLeave(): void {
  dragDepth = Math.max(0, dragDepth - 1)
  if (dragDepth === 0) dragActive.value = false
}

async function onDrop(event: DragEvent): Promise<void> {
  event.preventDefault()
  dragDepth = 0
  dragActive.value = false
  const files = event.dataTransfer?.files
  if (!files || files.length === 0) return
  if (files.length > 1) {
    showError(new Error('Bitte lade Bilder einzeln hoch.'))
    return
  }
  await uploadFile(files[0])
}

// --- Copy URL ---------------------------------------------------------------
async function copyUrl(item: MediaItem): Promise<void> {
  try {
    await navigator.clipboard.writeText(item.url)
    showSuccess('URL kopiert.')
  } catch {
    showError(new Error('Kopieren nicht möglich. Kopiere die URL manuell.'))
  }
}

// --- Alt text dialog --------------------------------------------------------
const altOpen = ref(false)
const altTarget = ref<MediaItem | null>(null)
const altText = ref('')
const savingAlt = ref(false)

function openAltDialog(item: MediaItem): void {
  altTarget.value = item
  altText.value = item.alt_text ?? ''
  altOpen.value = true
}

async function saveAltText(): Promise<void> {
  const target = altTarget.value
  if (!target) return
  savingAlt.value = true
  try {
    const value = altText.value.trim()
    await updateMedia(target.id, { alt_text: value || null })
    showSuccess('Alt-Text gespeichert.')
    altOpen.value = false
    await load()
  } catch (error) {
    showError(error)
  } finally {
    savingAlt.value = false
  }
}

// --- Delete -----------------------------------------------------------------
const deleteOpen = ref(false)
const deleteTarget = ref<MediaItem | null>(null)
const deleting = ref(false)

function askDelete(item: MediaItem): void {
  deleteTarget.value = item
  deleteOpen.value = true
}

// AlertDialogAction closes the dialog before the click handler runs; the target
// is therefore kept until the request has finished.
async function confirmDelete(): Promise<void> {
  const target = deleteTarget.value
  if (!target) return
  deleting.value = true
  try {
    await deleteMedia(target.id)
    showSuccess('Bild gelöscht.')
    await load()
  } catch (error) {
    showError(error)
  } finally {
    deleteTarget.value = null
    deleting.value = false
  }
}
</script>

<template>
  <div class="flex flex-col gap-5">
    <div class="flex flex-wrap items-center gap-3">
      <div>
        <h2 class="text-[30px] leading-[34px]">Medien</h2>
        <p class="mt-1 text-sm text-slate">
          Bilder hochladen, Alt-Texte pflegen und URLs für Seiten und Einträge kopieren.
        </p>
        <p class="mt-1 text-[12.5px] leading-[17px] text-slate">
          Es werden die neuesten 100 Bilder angezeigt; nutze die Suche, um ältere zu finden.
        </p>
      </div>
      <Button
        class="ml-auto"
        :disabled="uploading"
        data-testid="upload-button"
        @click="openFilePicker"
      >
        <Upload class="size-4" aria-hidden="true" />
        {{ uploading ? 'Wird hochgeladen …' : 'Bild hochladen' }}
      </Button>
      <input
        ref="fileInput"
        type="file"
        accept="image/jpeg,image/png,image/webp"
        class="hidden"
        aria-label="Bilddatei auswählen"
        data-testid="media-file-input"
        @change="onFileChange"
      />
    </div>

    <form
      class="flex flex-wrap items-center gap-2"
      role="search"
      data-testid="media-search-form"
      @submit.prevent="load"
    >
      <div class="relative w-full max-w-[320px]">
        <Search
          class="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-slate"
          aria-hidden="true"
        />
        <Input
          v-model="q"
          type="search"
          placeholder="Medien durchsuchen"
          aria-label="Medien durchsuchen"
          class="pl-9"
          data-testid="media-search"
        />
      </div>
      <Button type="submit" variant="outline" data-testid="media-search-button">Suchen</Button>
    </form>

    <div
      class="flex items-center justify-center gap-2 rounded-[10px] border border-dashed px-4 py-5 text-center text-sm transition-colors"
      :class="
        dragActive
          ? 'border-viridian bg-status-published-bg text-viridian'
          : 'border-line bg-paper text-slate'
      "
      data-testid="media-dropzone"
      @dragenter="onDragEnter"
      @dragover="onDragOver"
      @dragleave="onDragLeave"
      @drop="onDrop"
    >
      <ImagePlus class="size-4 shrink-0" aria-hidden="true" />
      <span>
        Bilder hierher ziehen oder über „Bild hochladen“ auswählen (JPEG, PNG, WebP, max. 5 MB).
      </span>
    </div>

    <div
      v-if="loading"
      class="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4"
      role="status"
      aria-busy="true"
      aria-label="Medien werden geladen"
      data-testid="media-loading"
    >
      <div
        v-for="n in 8"
        :key="n"
        class="rounded-[10px] border border-line bg-paper p-3"
      >
        <Skeleton class="aspect-square w-full rounded-[8px]" />
        <Skeleton class="mt-3 h-4 w-3/4" />
        <Skeleton class="mt-2 h-3 w-1/2" />
      </div>
    </div>

    <div
      v-else-if="loadError"
      role="alert"
      class="flex flex-col items-center gap-3 rounded-[10px] border border-line bg-paper px-6 py-12 text-center"
    >
      <h3 class="text-[22px] leading-tight">Medien konnten nicht geladen werden</h3>
      <p class="max-w-[420px] text-sm text-slate">
        Prüfe deine Verbindung und versuche es erneut.
      </p>
      <Button variant="outline" data-testid="retry-media" @click="load()">Erneut versuchen</Button>
    </div>

    <div v-else-if="items.length === 0" class="rounded-[10px] border border-line bg-paper">
      <EmptyState
        title="Noch keine Medien"
        :text="
          q.trim()
            ? 'Keine Bilder gefunden. Passe die Suche an oder lade ein neues Bild hoch.'
            : 'Lade das erste Bild hoch, um es in Seiten und Einträgen zu verwenden.'
        "
        action-label="Bild hochladen"
        @action="openFilePicker"
      />
    </div>

    <div
      v-else
      class="grid grid-cols-2 gap-4 sm:grid-cols-3 lg:grid-cols-4"
      data-testid="media-grid"
    >
      <article
        v-for="item in items"
        :key="item.id"
        class="flex flex-col overflow-hidden rounded-[10px] border border-line bg-paper"
        data-testid="media-card"
      >
        <img
          :src="item.url"
          :alt="item.alt_text ?? ''"
          class="aspect-square w-full bg-muted object-cover"
          loading="lazy"
        />
        <div class="flex flex-1 flex-col gap-2 p-3">
          <div class="min-w-0">
            <p
              class="truncate font-mono text-[12.5px] leading-[17px]"
              :title="item.filename"
            >
              {{ item.filename }}
            </p>
            <p class="mt-0.5 text-[12.5px] leading-[17px] text-slate">
              {{ item.content_type }} · {{ formatSize(item.size_bytes) }}
            </p>
          </div>
          <div class="mt-auto flex flex-wrap items-center gap-1">
            <Button
              variant="ghost"
              size="sm"
              class="px-2"
              :aria-label="`Alt-Text für ${item.filename} bearbeiten`"
              data-testid="edit-alt-text"
              @click="openAltDialog(item)"
            >
              Alt-Text
            </Button>
            <Button
              variant="ghost"
              size="icon-sm"
              class="ml-auto"
              :aria-label="`URL von ${item.filename} kopieren`"
              data-testid="copy-url"
              @click="copyUrl(item)"
            >
              <Copy class="size-4" aria-hidden="true" />
            </Button>
            <Button
              variant="ghost"
              size="icon-sm"
              class="text-destructive hover:text-destructive"
              :aria-label="`${item.filename} löschen`"
              data-testid="delete-media"
              @click="askDelete(item)"
            >
              <Trash2 class="size-4" aria-hidden="true" />
            </Button>
          </div>
        </div>
      </article>
    </div>

    <!-- Alt text dialog -->
    <Dialog v-model:open="altOpen">
      <DialogContent class="sm:max-w-[480px]">
        <DialogHeader>
          <DialogTitle>Alt-Text bearbeiten</DialogTitle>
          <DialogDescription>
            Beschreibe das Bild für Screenreader und Suchmaschinen.
          </DialogDescription>
        </DialogHeader>

        <form class="flex flex-col gap-4" data-testid="alt-text-form" @submit.prevent="saveAltText">
          <div class="flex flex-col gap-1.5">
            <Label for="media-alt-text">Alt-Text</Label>
            <Input
              id="media-alt-text"
              v-model="altText"
              maxlength="500"
              placeholder="Beschreibung des Bildes"
            />
            <p class="text-[12.5px] leading-[17px] text-slate">Höchstens 500 Zeichen.</p>
          </div>

          <DialogFooter>
            <Button type="button" variant="ghost" @click="altOpen = false">Abbrechen</Button>
            <Button type="submit" :disabled="savingAlt" data-testid="save-alt-text">
              {{ savingAlt ? 'Speichern …' : 'Speichern' }}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>

    <AlertDialog v-model:open="deleteOpen">
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Bild löschen?</AlertDialogTitle>
          <AlertDialogDescription>
            Möchtest du „{{ deleteTarget?.filename }}“ wirklich löschen? Solange das Bild in Seiten
            oder Einträgen verwendet wird, kann es nicht gelöscht werden.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Abbrechen</AlertDialogCancel>
          <AlertDialogAction
            class="bg-destructive text-white hover:bg-destructive/90"
            :disabled="deleting"
            data-testid="confirm-delete-media"
            @click="confirmDelete"
          >
            {{ deleting ? 'Löschen …' : 'Löschen' }}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  </div>
</template>
