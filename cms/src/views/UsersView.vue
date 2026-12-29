<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { Plus, Pencil, Trash2 } from '@lucide/vue'

import {
  createUser,
  deleteUser,
  listUsers,
  updateUser,
} from '@/api/users'
import type { Role, User } from '@/api/types'
import { useAuthStore } from '@/stores/auth'
import { useToast } from '@/composables/useToast'
import { formatDateTime, initials } from '@/utils/format'
import { Button } from '@/components/ui/button'
import { Badge } from '@/components/ui/badge'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Avatar, AvatarFallback } from '@/components/ui/avatar'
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
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import EmptyState from '@/components/EmptyState.vue'

const auth = useAuthStore()
const { showSuccess, showError } = useToast()

const users = ref<User[]>([])
const loading = ref(true)
const loadError = ref(false)
let loadSequence = 0

async function load(): Promise<void> {
  const sequence = ++loadSequence
  loading.value = true
  loadError.value = false
  try {
    const result = await listUsers()
    if (sequence !== loadSequence) return
    users.value = result
  } catch (error) {
    if (sequence !== loadSequence) return
    loadError.value = true
    showError(error)
  } finally {
    if (sequence === loadSequence) loading.value = false
  }
}

onMounted(load)

// --- Create / edit dialog ---------------------------------------------------
const dialogOpen = ref(false)
const editing = ref<User | null>(null)
const saving = ref(false)
const formError = ref('')

const form = reactive({
  email: '',
  name: '',
  role: 'editor' as Role,
  password: '',
  is_active: true,
})

function clearFormError(): void {
  formError.value = ''
}

function openDialog(user?: User): void {
  editing.value = user ?? null
  formError.value = ''
  form.email = user?.email ?? ''
  form.name = user?.name ?? ''
  form.role = user?.role ?? 'editor'
  form.password = ''
  form.is_active = user?.is_active ?? true
  dialogOpen.value = true
}

function validateForm(): string | null {
  if (!form.name.trim()) return 'Bitte gib einen Namen ein.'
  if (!/.+@.+\..+/.test(form.email.trim())) return 'Das ist keine gültige E-Mail-Adresse.'
  if (!editing.value && form.password.length < 8)
    return 'Das Passwort muss mindestens 8 Zeichen lang sein.'
  if (editing.value && form.password && form.password.length < 8)
    return 'Das Passwort muss mindestens 8 Zeichen lang sein.'
  return null
}

async function save(): Promise<void> {
  const problem = validateForm()
  if (problem) {
    formError.value = problem
    return
  }
  saving.value = true
  formError.value = ''
  try {
    if (editing.value) {
      const payload: Record<string, unknown> = {
        email: form.email.trim().toLowerCase(),
        name: form.name.trim(),
        role: form.role,
        is_active: form.is_active,
      }
      if (form.password) payload.password = form.password
      await updateUser(editing.value.id, payload)
      showSuccess('Nutzer gespeichert.')
      if (editing.value.id === auth.user?.id) await auth.refreshUser()
    } else {
      await createUser({
        email: form.email.trim().toLowerCase(),
        name: form.name.trim(),
        role: form.role,
        password: form.password,
        is_active: form.is_active,
      })
      showSuccess('Nutzer angelegt.')
    }
    dialogOpen.value = false
    await load()
  } catch (error) {
    formError.value = error instanceof Error ? error.message : 'Speichern fehlgeschlagen.'
  } finally {
    saving.value = false
  }
}

// --- Delete -----------------------------------------------------------------
const deleteOpen = ref(false)
const deleteTarget = ref<User | null>(null)
const deleting = ref(false)

function askDelete(user: User): void {
  deleteTarget.value = user
  deleteOpen.value = true
}

// AlertDialogAction closes the dialog before the click handler runs; the target
// is therefore kept until the request has finished.
async function confirmDelete(): Promise<void> {
  const target = deleteTarget.value
  if (!target) return
  deleting.value = true
  try {
    await deleteUser(target.id)
    showSuccess(`Nutzer „${target.name}“ wurde gelöscht.`)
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
        <h2 class="text-[30px] leading-[34px]">Benutzer</h2>
        <p class="mt-1 text-sm text-slate">
          Admins verwalten Schema und Benutzer, Editoren pflegen Inhalte.
        </p>
        <p class="mt-1 text-[12.5px] leading-[17px] text-slate">
          Es werden die neuesten 100 Benutzer angezeigt.
        </p>
      </div>
      <Button class="ml-auto" data-testid="new-user-button" @click="openDialog()">
        <Plus class="size-4" aria-hidden="true" />
        Neuer Benutzer
      </Button>
    </div>

    <div class="rounded-[10px] border border-line bg-paper">
      <div v-if="loading" class="flex flex-col gap-3 p-5" aria-label="Benutzer werden geladen">
        <Skeleton v-for="n in 3" :key="n" class="h-10 w-full" />
      </div>

      <div v-else-if="loadError" role="alert" class="flex flex-col items-center gap-3 px-6 py-12 text-center">
        <h3 class="text-[22px] leading-tight">Benutzer konnten nicht geladen werden</h3>
        <p class="max-w-[420px] text-sm text-slate">
          Prüfe deine Verbindung und versuche es erneut.
        </p>
        <Button variant="outline" @click="load()">Erneut versuchen</Button>
      </div>

      <EmptyState
        v-else-if="users.length === 0"
        title="Noch keine Benutzer"
        text="Lege den ersten Benutzer an, um Zugriff auf die Verwaltung zu geben."
        action-label="Benutzer anlegen"
        @action="openDialog()"
      />

      <table v-else class="w-full text-left text-sm" data-testid="users-table">
        <caption class="sr-only">Benutzer der Verwaltung</caption>
        <thead>
          <tr class="border-b border-line text-[12.5px] leading-[17px] text-slate">
            <th scope="col" class="px-4 py-2.5 font-medium">Name</th>
            <th scope="col" class="px-4 py-2.5 font-medium">E-Mail</th>
            <th scope="col" class="px-4 py-2.5 font-medium">Rolle</th>
            <th scope="col" class="px-4 py-2.5 font-medium">Status</th>
            <th scope="col" class="px-4 py-2.5 font-medium">Angelegt</th>
            <th scope="col" class="px-4 py-2.5 text-right font-medium">Aktionen</th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="user in users"
            :key="user.id"
            class="border-b border-line last:border-b-0"
            data-testid="user-row"
          >
            <td class="px-4 py-3">
              <div class="flex items-center gap-2.5">
                <Avatar class="size-8">
                  <AvatarFallback class="bg-muted text-[12.5px] text-ink">
                    {{ initials(user.name) }}
                  </AvatarFallback>
                </Avatar>
                <span class="font-medium">{{ user.name }}</span>
                <span
                  v-if="user.id === auth.user?.id"
                  class="text-[12.5px] text-slate"
                >
                  (du)
                </span>
              </div>
            </td>
            <td class="px-4 py-3 text-slate">{{ user.email }}</td>
            <td class="px-4 py-3">
              <Badge
                :variant="user.role === 'admin' ? 'default' : 'secondary'"
                class="rounded-full"
              >
                {{ user.role === 'admin' ? 'Admin' : 'Editor' }}
              </Badge>
            </td>
            <td class="px-4 py-3">
              <span
                class="inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-[12.5px]"
                :class="
                  user.is_active
                    ? 'bg-status-published-bg text-status-published'
                    : 'bg-muted text-slate'
                "
              >
                {{ user.is_active ? 'Aktiv' : 'Deaktiviert' }}
              </span>
            </td>
            <td class="px-4 py-3 text-slate">{{ formatDateTime(user.created_at) }}</td>
            <td class="px-4 py-3 text-right">
              <DropdownMenu>
                <DropdownMenuTrigger as-child>
                  <Button
                    variant="ghost"
                    size="sm"
                    :aria-label="`Aktionen für ${user.name}`"
                    data-testid="user-actions"
                  >
                    Aktionen
                  </Button>
                </DropdownMenuTrigger>
                <DropdownMenuContent align="end">
                  <DropdownMenuItem data-testid="edit-user" @select="openDialog(user)">
                    <Pencil class="size-4" aria-hidden="true" />
                    Bearbeiten
                  </DropdownMenuItem>
                  <DropdownMenuItem
                    :disabled="user.id === auth.user?.id"
                    variant="destructive"
                    data-testid="delete-user"
                    @select="askDelete(user)"
                  >
                    <Trash2 class="size-4" aria-hidden="true" />
                    Löschen
                  </DropdownMenuItem>
                </DropdownMenuContent>
              </DropdownMenu>
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- Create / edit dialog -->
    <Dialog v-model:open="dialogOpen">
      <DialogContent class="sm:max-w-[480px]">
        <DialogHeader>
          <DialogTitle>
            {{ editing ? 'Benutzer bearbeiten' : 'Neuer Benutzer' }}
          </DialogTitle>
          <DialogDescription>
            {{
              editing
                ? 'Ändere Name, E-Mail, Rolle oder Passwort.'
                : 'Lege ein Konto für die Verwaltung an.'
            }}
          </DialogDescription>
        </DialogHeader>

        <form class="flex flex-col gap-4" novalidate @submit.prevent="save">
          <div
            v-if="formError"
            id="user-form-error"
            role="alert"
            class="rounded-[8px] border border-status-error/25 bg-status-error-bg px-3 py-2 text-sm text-status-error"
          >
            {{ formError }}
          </div>

          <div class="flex flex-col gap-1.5">
            <Label for="user-name">Name</Label>
            <Input
              id="user-name"
              v-model="form.name"
              placeholder="Vor- und Nachname"
              :aria-invalid="formError.includes('Name')"
              aria-describedby="user-form-error"
              @update:model-value="clearFormError"
            />
          </div>
          <div class="flex flex-col gap-1.5">
            <Label for="user-email">E-Mail-Adresse</Label>
            <Input
              id="user-email"
              v-model="form.email"
              type="email"
              placeholder="name@beispiel.de"
              :aria-invalid="formError.includes('E-Mail')"
              aria-describedby="user-form-error"
              @update:model-value="clearFormError"
            />
          </div>
          <div class="flex flex-col gap-1.5">
            <Label for="user-role">Rolle</Label>
            <select
              id="user-role"
              v-model="form.role"
              :disabled="editing?.id === auth.user?.id"
              class="h-9 w-full rounded-[8px] border border-input bg-paper px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-60"
            >
              <option value="editor">Editor</option>
              <option value="admin">Admin</option>
            </select>
          </div>
          <div class="flex flex-col gap-1.5">
            <Label for="user-password">
              {{ editing ? 'Neues Passwort (optional)' : 'Passwort' }}
            </Label>
            <Input
              id="user-password"
              v-model="form.password"
              type="password"
              autocomplete="new-password"
              maxlength="72"
              placeholder="Mindestens 8 Zeichen"
              :aria-invalid="formError.includes('Passwort')"
              aria-describedby="user-form-error"
              @update:model-value="clearFormError"
            />
          </div>
          <label class="flex items-center gap-2 text-sm">
            <input
              v-model="form.is_active"
              type="checkbox"
              :disabled="editing?.id === auth.user?.id"
              class="size-4 accent-[var(--viridian)] disabled:opacity-60"
            />
            Konto aktiv
          </label>
          <p v-if="editing?.id === auth.user?.id" class="text-[12.5px] leading-[17px] text-slate">
            Rolle und Aktivstatus deines eigenen Kontos kannst du nicht ändern.
          </p>

          <DialogFooter>
            <Button type="button" variant="ghost" @click="dialogOpen = false">Abbrechen</Button>
            <Button type="submit" :disabled="saving">
              {{ saving ? 'Speichern …' : 'Speichern' }}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>

    <AlertDialog v-model:open="deleteOpen">
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>Benutzer löschen?</AlertDialogTitle>
          <AlertDialogDescription>
            Möchtest du „{{ deleteTarget?.name }}“ wirklich löschen? Diese Aktion kann nicht
            rückgängig gemacht werden.
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>Abbrechen</AlertDialogCancel>
          <AlertDialogAction
            class="bg-destructive text-white hover:bg-destructive/90"
            :disabled="deleting"
            data-testid="confirm-delete-user"
            @click="confirmDelete"
          >
            {{ deleting ? 'Löschen …' : 'Löschen' }}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  </div>
</template>
