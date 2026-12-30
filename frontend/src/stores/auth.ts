import { ref } from 'vue'
import { defineStore } from 'pinia'
import { api } from '../api'

interface Profile {
  id: string
  username: string
}

export const useAuth = defineStore('auth', () => {
  const user = ref<Profile | null>(null)

  async function restore() {
    user.value = (await api.get<Profile>('/auth/me')).data
  }

  async function login(username: string, password: string) {
    user.value = (await api.post<Profile>('/auth/login', { username, password })).data
  }

  async function logout() {
    await api.post('/auth/logout')
    user.value = null
  }

  return { user, restore, login, logout }
})
